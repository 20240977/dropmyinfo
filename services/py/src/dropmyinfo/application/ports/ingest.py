"""수집(업로드·매니페스트·메모·URL) 포트 (구현설계서 7.3, 8.2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True)
class UploadRecord:
    id: UUID
    sha256: str
    size_bytes: int
    filename: str
    relative_path: str | None
    source_id: UUID | None
    source_modified_at: datetime | None
    part_size: int
    received_parts: tuple[int, ...]
    state: str
    duplicate_policy: str
    result: dict[str, Any] | None

    @property
    def total_parts(self) -> int:
        if self.size_bytes == 0:
            return 0
        return -(-self.size_bytes // self.part_size)


@dataclass(frozen=True)
class NewItem:
    """새 자료 + 첫 버전 + 출처 + 처리 작업을 한 트랜잭션에서 만든다."""

    item_id: UUID
    version_id: UUID
    job_id: UUID
    item_kind: str
    ext: str
    format_cluster: str
    system_title: str
    original_name: str
    relative_path: str | None
    source_modified_at: datetime | None
    blob_sha256: str
    blob_size: int
    blob_mime: str
    blob_storage_path: str
    source_id: UUID | None
    url: str | None
    processing_state: str
    job_step: str
    tags: tuple[str, ...] = ()
    created_by: str = "system"
    user_title: str | None = None


@dataclass(frozen=True)
class ExistingMatch:
    item_id: UUID
    same_source: bool


class IngestRepository(Protocol):
    async def create_source(self, source_id: UUID, kind: str, display_name: str, now: datetime) -> None: ...

    async def list_sources(self) -> list[dict[str, Any]]: ...

    async def touch_source(self, source_id: UUID, file_count: int, now: datetime) -> None: ...

    async def find_by_sha(
        self, sha256s: list[str], source_id: UUID | None, paths: dict[str, str]
    ) -> dict[str, ExistingMatch]: ...

    async def create_upload(self, rec: UploadRecord, now: datetime, expires_at: datetime) -> None: ...

    async def get_upload(self, upload_id: UUID) -> UploadRecord | None: ...

    async def add_part(self, upload_id: UUID, part: int) -> None: ...

    async def finish_upload(self, upload_id: UUID, state: str, result: dict[str, Any] | None) -> None: ...

    async def create_item(
        self, new: NewItem, now: datetime, *, upload_id: UUID | None = None, dedupe: bool = False
    ) -> dict[str, Any]:
        """자료·버전·작업을 한 트랜잭션으로 만든다. 결과 {item_id, job_id, duplicate}.

        upload_id: 같은 트랜잭션에서 업로드를 완료로 표시한다(이미 완료면 그 결과를 돌려준다).
        dedupe: 같은 내용(해시)의 자료가 이미 있으면 새로 만들지 않고 그 자료를 돌려준다(동시 드롭 대비).
        """
        ...

    async def add_item_source(
        self, item_id: UUID, source_id: UUID, relative_path: str, url: str | None, now: datetime
    ) -> None: ...

    async def expired_uploads(self, now: datetime) -> list[UUID]: ...

    async def mark_seen(self, source_id: UUID, relative_paths: list[str], now: datetime) -> int: ...


class JobQueue(Protocol):
    def enqueue(self, job_id: UUID, step: str, delay_ms: int = 0) -> None: ...


class FileTypeDetector(Protocol):
    def detect(self, head: bytes, filename: str) -> str: ...
