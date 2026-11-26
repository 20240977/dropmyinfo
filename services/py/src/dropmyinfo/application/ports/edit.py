"""자료 편집 저장소 포트 (Phase 17, FR-EDT-001~007)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True)
class EditTarget:
    item_id: UUID
    item_kind: str
    current_version_id: UUID
    version_no: int
    blob_sha256: str | None
    original_name: str
    relative_path: str | None
    user_title: str | None
    system_title: str


@dataclass(frozen=True)
class NewVersion:
    item_id: UUID
    base_version_id: UUID
    version_id: UUID
    job_id: UUID
    blob_sha256: str
    blob_size: int
    blob_mime: str
    blob_storage_path: str
    system_title: str
    user_title: str | None
    title_changed: bool
    before_preview: str
    after_preview: str


class VersionConflict(Exception):
    """편집을 시작한 뒤 다른 곳에서 새 버전이 저장됨."""


class ItemEditRepository(Protocol):
    async def edit_target(self, item_id: UUID) -> EditTarget | None: ...

    async def save_version(self, new: NewVersion, now: datetime) -> int: ...

    async def put_annotation(self, item_id: UUID, body: str, now: datetime) -> bool: ...

    async def get_annotation(self, item_id: UUID) -> dict[str, Any] | None: ...

    async def update_meta(
        self, item_id: UUID, title: str | None, set_title: bool, tags: list[str] | None, now: datetime
    ) -> bool: ...

    async def history(self, item_id: UUID) -> list[dict[str, Any]]: ...

    async def versions(self, item_id: UUID) -> list[dict[str, Any]]: ...

    async def set_deleted(self, item_id: UUID, deleted: bool, now: datetime) -> bool | None: ...
