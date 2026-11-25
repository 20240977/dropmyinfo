"""원본 저장소 포트 (구현설계서 8.2)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class StoredBlob:
    sha256: str
    size_bytes: int
    storage_path: str  # 데이터 루트 기준 상대 경로 (예: originals/ab/cd/<sha256>)
    created: bool  # 이번 호출로 새로 썼으면 True, 이미 있던 같은 해시면 False


class HashMismatchError(ValueError):
    def __init__(self, expected: str, actual: str) -> None:
        super().__init__(f"SHA-256 불일치: 기대 {expected}, 실제 {actual}")
        self.expected = expected
        self.actual = actual


class BlobStore(Protocol):
    def put(self, chunks: Iterable[bytes], expected_sha256: str | None = None) -> StoredBlob: ...

    def put_file(self, source: Path, expected_sha256: str | None = None) -> StoredBlob: ...

    def open(self, sha256: str) -> Iterator[bytes]: ...

    def path_of(self, sha256: str) -> Path: ...

    def exists(self, sha256: str) -> bool: ...

    def verify(self, sha256: str) -> bool: ...
