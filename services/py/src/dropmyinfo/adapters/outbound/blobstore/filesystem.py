"""로컬 파일 시스템 원본 저장소 (구현설계서 7.3, 8.2 / FR-STO-003·004).

임시 파일 → fsync → os.replace 순서로 원자적으로 저장한다. 같은 해시는 한 번만 저장한다.
저장한 원본은 이후 절대 덮어쓰지 않는다.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path

from dropmyinfo.application.ports.blob_store import HashMismatchError, StoredBlob

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
CHUNK = 1024 * 1024


def _check(sha256: str) -> str:
    value = sha256.lower()
    if not _SHA256.match(value):
        raise ValueError(f"올바른 SHA-256이 아닙니다: {sha256!r}")
    return value


class FileSystemBlobStore:
    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._root = data_dir / "originals"
        self._tmp = self._root / ".tmp"
        self._tmp.mkdir(parents=True, exist_ok=True)

    def relative_path(self, sha256: str) -> str:
        h = _check(sha256)
        return f"originals/{h[:2]}/{h[2:4]}/{h}"

    def path_of(self, sha256: str) -> Path:
        return self._data_dir / self.relative_path(sha256)

    def exists(self, sha256: str) -> bool:
        return self.path_of(sha256).is_file()

    def put(self, chunks: Iterable[bytes], expected_sha256: str | None = None) -> StoredBlob:
        expected = _check(expected_sha256) if expected_sha256 else None
        digest = hashlib.sha256()
        size = 0
        fd, tmp_name = tempfile.mkstemp(dir=self._tmp, prefix="put-")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                for chunk in chunks:
                    if not chunk:
                        continue
                    digest.update(chunk)
                    size += len(chunk)
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            actual = digest.hexdigest()
            if expected and actual != expected:
                raise HashMismatchError(expected, actual)
            return self._commit(tmp, actual, size)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()

    def put_file(self, source: Path, expected_sha256: str | None = None) -> StoredBlob:
        def read() -> Iterator[bytes]:
            with source.open("rb") as fh:
                while block := fh.read(CHUNK):
                    yield block

        return self.put(read(), expected_sha256)

    def _commit(self, tmp: Path, sha256: str, size: int) -> StoredBlob:
        final = self.path_of(sha256)
        rel = self.relative_path(sha256)
        if final.is_file():
            return StoredBlob(sha256=sha256, size_bytes=size, storage_path=rel, created=False)
        final.parent.mkdir(parents=True, exist_ok=True)
        try:
            # 같은 해시가 동시에 들어와도 먼저 들어간 파일을 덮어쓰지 않는다
            os.link(tmp, final)
            created = True
        except FileExistsError:
            created = False
        except OSError:
            # 하드 링크를 지원하지 않는 파일 시스템: 원자적 이동으로 대체
            if final.exists():
                created = False
            else:
                os.replace(tmp, final)
                created = True
        # 하드 링크는 속성을 공유하므로 임시 이름을 먼저 지운 뒤 읽기 전용으로 바꾼다 (Windows)
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        if created:
            with contextlib.suppress(OSError):
                os.chmod(final, 0o444)
            _fsync_dir(final.parent)
        return StoredBlob(sha256=sha256, size_bytes=size, storage_path=rel, created=created)

    def open(self, sha256: str) -> Iterator[bytes]:
        path = self.path_of(sha256)
        with path.open("rb") as fh:
            while block := fh.read(CHUNK):
                yield block

    def verify(self, sha256: str) -> bool:
        path = self.path_of(sha256)
        if not path.is_file():
            return False
        digest = hashlib.sha256()
        for block in self.open(sha256):
            digest.update(block)
        return digest.hexdigest() == _check(sha256)


def _fsync_dir(path: Path) -> None:
    """디렉터리 항목까지 디스크에 기록 (Windows에서는 지원하지 않으므로 무시)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
