"""재개 가능한 업로드와 매니페스트 중복 판정 (구현설계서 7.3, FR-ING-008·009·010)."""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from dropmyinfo.application.ports.blob_store import BlobStore, HashMismatchError
from dropmyinfo.application.ports.ingest import (
    FileTypeDetector,
    IngestRepository,
    JobQueue,
    NewItem,
    UploadRecord,
)
from dropmyinfo.domain.filenames import last_segment, strip_invisible_name
from dropmyinfo.domain.item import cluster_for, ext_of, kind_for_ext, title_from_filename

DEFAULT_PART_SIZE = 8 * 1024 * 1024
MAX_PART_SIZE = 16 * 1024 * 1024
UPLOAD_TTL = timedelta(hours=24)


class IngestError(Exception):
    def __init__(self, status: int, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass(frozen=True)
class ManifestEntry:
    relative_path: str
    filename: str
    size: int
    sha256: str
    last_modified: datetime | None = None


def safe_filename(name: str) -> str:
    """경로 구분자·제어 문자·방향 제어·폭 없는 글자를 제거한 표시용 파일명."""
    base = last_segment(strip_invisible_name(name))
    cleaned = "".join(ch for ch in base if ch not in '<>:"|?*').strip(" .")
    return cleaned[:255] or "이름 없는 파일"


def safe_relative_path(path: str | None) -> str | None:
    if not path:
        return None
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    cleaned = [c for c in (strip_invisible_name(p) for p in parts) if c not in ("", ".", "..")]
    return "/".join(cleaned)[:1024] or None


class UploadService:
    def __init__(
        self,
        repo: IngestRepository,
        blobs: BlobStore,
        queue: JobQueue,
        detector: FileTypeDetector,
        uploads_dir: Path,
        max_file_bytes: int,
        clock: Callable[[], datetime],
    ) -> None:
        self._repo = repo
        self._blobs = blobs
        self._queue = queue
        self._detector = detector
        self._dir = uploads_dir
        self._max = max_file_bytes
        self._clock = clock

    # ── 매니페스트 ───────────────────────────────────────────────
    async def check_manifest(
        self, source_id: UUID | None, entries: list[ManifestEntry]
    ) -> list[dict[str, Any]]:
        paths = {e.sha256.lower(): safe_relative_path(e.relative_path) or e.filename for e in entries}
        matches = await self._repo.find_by_sha(list(paths), source_id, paths)
        out: list[dict[str, Any]] = []
        for e in entries:
            sha = e.sha256.lower()
            base: dict[str, Any] = {"relative_path": e.relative_path, "sha256": sha}
            if e.size > self._max:
                out.append(
                    {**base, "result": "too_large", "code": "UPLOAD_TOO_LARGE", "max_bytes": self._max}
                )
            elif sha in matches:
                m = matches[sha]
                kind = "duplicate_same_source" if m.same_source else "duplicate_other"
                out.append({**base, "result": kind, "item_id": str(m.item_id)})
            else:
                out.append({**base, "result": "new"})
        return out

    async def link_existing(self, source_id: UUID, entries: list[tuple[str, str]]) -> int:
        """이미 저장된 내용의 파일은 다시 올리지 않고 이 연결 폴더 출처만 기록한다."""
        shas = [sha.lower() for _, sha in entries]
        matches = await self._repo.find_by_sha(shas, source_id, {})
        now = self._clock()
        linked = 0
        for path, sha in entries:
            m = matches.get(sha.lower())
            if m is None:
                continue
            await self._repo.add_item_source(
                m.item_id, source_id, safe_relative_path(path) or path, None, now
            )
            linked += 1
        return linked

    # ── 업로드 ───────────────────────────────────────────────────
    async def create(
        self,
        *,
        sha256: str,
        size: int,
        filename: str,
        relative_path: str | None,
        source_id: UUID | None,
        source_modified_at: datetime | None,
        part_size: int = DEFAULT_PART_SIZE,
        duplicate_policy: str = "add_source",
    ) -> UploadRecord:
        if size > self._max:
            raise IngestError(
                413, "UPLOAD_TOO_LARGE", f"파일이 최대 크기({self._max // (1024 * 1024)}MB)를 넘습니다."
            )
        if size < 0 or not (0 < part_size <= MAX_PART_SIZE):
            raise IngestError(422, "INVALID_REQUEST", "업로드 크기 정보가 올바르지 않습니다.")
        if duplicate_policy not in ("add_source", "new_item"):
            raise IngestError(422, "INVALID_REQUEST", "중복 처리 방식이 올바르지 않습니다.")
        rec = UploadRecord(
            id=uuid4(),
            sha256=sha256.lower(),
            size_bytes=size,
            filename=safe_filename(filename),
            relative_path=safe_relative_path(relative_path),
            source_id=source_id,
            source_modified_at=source_modified_at,
            part_size=part_size,
            received_parts=(),
            state="open",
            duplicate_policy=duplicate_policy,
            result=None,
        )
        now = self._clock()
        await self._repo.create_upload(rec, now, now + UPLOAD_TTL)
        (self._dir / str(rec.id)).mkdir(parents=True, exist_ok=True)
        return rec

    async def _open_upload(self, upload_id: UUID) -> UploadRecord:
        rec = await self._repo.get_upload(upload_id)
        if rec is None:
            raise IngestError(404, "UPLOAD_NOT_FOUND", "업로드를 찾을 수 없습니다. 다시 시작하세요.")
        return rec

    async def status(self, upload_id: UUID) -> UploadRecord:
        return await self._open_upload(upload_id)

    async def put_part(self, upload_id: UUID, part: int, data: bytes) -> UploadRecord:
        rec = await self._open_upload(upload_id)
        if rec.state != "open":
            return rec
        if not (0 <= part < rec.total_parts):
            raise IngestError(422, "INVALID_PART", "파트 번호가 올바르지 않습니다.")
        expected = min(rec.part_size, rec.size_bytes - part * rec.part_size)
        if len(data) != expected:
            raise IngestError(422, "INVALID_PART", "파트 크기가 올바르지 않습니다.", retryable=True)
        folder = self._dir / str(upload_id)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f"{part:06d}.tmp"
        tmp.write_bytes(data)
        tmp.replace(folder / f"{part:06d}.part")
        await self._repo.add_part(upload_id, part)
        return await self._open_upload(upload_id)

    def _iter_parts(self, rec: UploadRecord) -> Iterator[bytes]:
        folder = self._dir / str(rec.id)
        for n in range(rec.total_parts):
            with (folder / f"{n:06d}.part").open("rb") as fh:
                while block := fh.read(1024 * 1024):
                    yield block

    async def complete(self, upload_id: UUID) -> dict[str, Any]:
        rec = await self._open_upload(upload_id)
        if rec.state == "completed" and rec.result:
            return rec.result  # 멱등: 같은 완료 요청 반복
        missing = sorted(set(range(rec.total_parts)) - set(rec.received_parts))
        if missing:
            raise IngestError(409, "UPLOAD_INCOMPLETE", "아직 받지 못한 부분이 있습니다.", retryable=True)
        try:
            stored = self._blobs.put(self._iter_parts(rec), rec.sha256)
        except HashMismatchError as exc:
            await self._repo.finish_upload(upload_id, "failed", None)
            self._cleanup(upload_id)
            raise IngestError(
                422, "UPLOAD_HASH_MISMATCH", "파일이 전송 중 바뀌었습니다. 다시 시도하세요.", True
            ) from exc
        except OSError as exc:
            raise IngestError(507, "STORAGE_FULL", "저장 공간이 부족하거나 쓸 수 없습니다.", True) from exc

        now = self._clock()
        matches = await self._repo.find_by_sha(
            [rec.sha256], rec.source_id, {rec.sha256: rec.relative_path or rec.filename}
        )
        if rec.sha256 in matches and rec.duplicate_policy == "add_source":
            item_id = matches[rec.sha256].item_id
            if rec.source_id:
                await self._repo.add_item_source(
                    item_id, rec.source_id, rec.relative_path or rec.filename, None, now
                )
            result = {"item_id": str(item_id), "job_id": None, "duplicate": True}
        else:
            with self._blobs.path_of(rec.sha256).open("rb") as fh:
                head = fh.read(8192)
            mime = self._detector.detect(head, rec.filename)
            ext = ext_of(rec.filename)
            new = NewItem(
                item_id=uuid4(),
                version_id=uuid4(),
                job_id=uuid4(),
                item_kind=kind_for_ext(ext).value,
                ext=ext,
                format_cluster=cluster_for(ext).value,
                system_title=title_from_filename(rec.filename),
                original_name=rec.filename,
                relative_path=rec.relative_path or rec.filename,
                source_modified_at=rec.source_modified_at,
                blob_sha256=stored.sha256,
                blob_size=stored.size_bytes,
                blob_mime=mime,
                blob_storage_path=stored.storage_path,
                source_id=rec.source_id,
                url=None,
                processing_state="STORED",
                job_step="extract",
            )
            # 자료 등록과 업로드 완료 표시를 한 트랜잭션으로: 커밋 직후 죽어도 재시도가 자료를 또 만들지 않는다
            result = await self._repo.create_item(
                new, now, upload_id=upload_id, dedupe=rec.duplicate_policy == "add_source"
            )
            if result.get("job_id") == str(new.job_id):
                self._queue.enqueue(new.job_id, "extract")
            self._cleanup(upload_id)
            return result
        await self._repo.finish_upload(upload_id, "completed", result)
        self._cleanup(upload_id)
        return result

    def _cleanup(self, upload_id: UUID) -> None:
        with contextlib.suppress(OSError):
            shutil.rmtree(self._dir / str(upload_id))

    async def purge_expired(self) -> int:
        ids = await self._repo.expired_uploads(self._clock())
        for upload_id in ids:
            self._cleanup(upload_id)
            await self._repo.finish_upload(upload_id, "expired", None)
        return len(ids)
