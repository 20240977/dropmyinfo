"""원본 저장소: 원자적 저장, 해시 검증, 중복 1회 저장 (FR-STO-003·004)."""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest

from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.application.ports.blob_store import HashMismatchError

DATA = "네트워크 프로그래밍 과제 안내".encode() * 1000
SHA = hashlib.sha256(DATA).hexdigest()


def chunks(data: bytes, size: int = 4096) -> Iterator[bytes]:
    for i in range(0, len(data), size):
        yield data[i : i + size]


def test_put_stores_by_hash_path(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)
    blob = store.put(chunks(DATA), SHA)
    assert blob.created
    assert blob.storage_path == f"originals/{SHA[:2]}/{SHA[2:4]}/{SHA}"
    assert (tmp_path / blob.storage_path).read_bytes() == DATA
    assert store.verify(SHA)


def test_same_content_stored_once(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)
    first = store.put(chunks(DATA))
    second = store.put(chunks(DATA))
    assert first.created and not second.created
    files = [p for p in (tmp_path / "originals").rglob("*") if p.is_file()]
    assert len(files) == 1


def test_hash_mismatch_leaves_nothing(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)
    with pytest.raises(HashMismatchError):
        store.put(chunks(DATA), "0" * 64)
    assert not any(p.is_file() for p in (tmp_path / "originals").rglob("*"))


def test_failure_mid_write_leaves_no_partial_file(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)

    def broken() -> Iterator[bytes]:
        yield DATA[:100]
        raise OSError("디스크 오류 흉내")

    with pytest.raises(OSError, match="디스크"):
        store.put(broken())
    assert not any(p.is_file() for p in (tmp_path / "originals").rglob("*"))


def test_existing_original_is_never_overwritten(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)
    store.put(chunks(DATA))
    path = store.path_of(SHA)
    before = path.stat().st_mtime_ns
    store.put(chunks(DATA))
    assert path.stat().st_mtime_ns == before


def test_verify_detects_tampering(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)
    store.put(chunks(DATA))
    path = store.path_of(SHA)
    path.chmod(0o644)
    path.write_bytes(b"tampered")
    assert not store.verify(SHA)
    assert not store.verify("f" * 64)


def test_rejects_invalid_hash(tmp_path: Path) -> None:
    store = FileSystemBlobStore(tmp_path)
    with pytest.raises(ValueError, match="SHA-256"):
        store.path_of("../../etc/passwd")


def test_put_file_and_open_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "in.bin"
    src.write_bytes(DATA)
    store = FileSystemBlobStore(tmp_path / "data")
    blob = store.put_file(src, SHA)
    assert b"".join(store.open(blob.sha256)) == DATA
