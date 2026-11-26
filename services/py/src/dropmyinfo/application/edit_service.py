"""자료 편집 (Phase 17, FR-EDT-001~007, PRD UI-5.8).

- 본문 편집은 직접 작성 메모와 Markdown만 된다. 외부 원본 파일은 편집 UI도 API도 없다 (FR-EDT-005).
- 본문을 고치면 원본을 덮어쓰지 않고 새 버전을 만든다. 이전 버전은 그대로 남는다.
- 사용자 메모는 원문과 다른 테이블에 둔다 (FR-EDT-002).
- 모든 변경은 이전 값·새 값·시각·주체를 revisions에 남긴다 (FR-EDT-003).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from dropmyinfo.application.capture_service import MAX_NOTE_CHARS, clean_tags
from dropmyinfo.application.ports.blob_store import BlobStore
from dropmyinfo.application.ports.edit import ItemEditRepository, NewVersion, VersionConflict
from dropmyinfo.application.ports.ingest import JobQueue
from dropmyinfo.application.upload_service import IngestError
from dropmyinfo.domain.item import title_from_text

EDITABLE_KINDS = frozenset({"note", "markdown"})
MAX_ANNOTATION_CHARS = 20_000
MAX_TITLE_CHARS = 200
PREVIEW_CHARS = 120


def preview(body: str) -> str:
    flat = " ".join(body.split())
    return flat[:PREVIEW_CHARS] + ("…" if len(flat) > PREVIEW_CHARS else "")


class EditService:
    def __init__(
        self, repo: ItemEditRepository, blobs: BlobStore, queue: JobQueue, clock: Callable[[], datetime]
    ) -> None:
        self._repo = repo
        self._blobs = blobs
        self._queue = queue
        self._clock = clock

    async def _target(self, item_id: UUID) -> Any:
        target = await self._repo.edit_target(item_id)
        if target is None:
            raise IngestError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.")
        return target

    async def save_body(
        self, item_id: UUID, base_version_id: UUID, body: str, title: str | None
    ) -> dict[str, Any]:
        target = await self._target(item_id)
        if target.item_kind not in EDITABLE_KINDS:
            raise IngestError(
                422, "NOT_EDITABLE", "PC의 원본 파일은 앱에서 편집하지 않습니다. 메모 탭을 이용하세요."
            )
        if not body.strip():
            raise IngestError(422, "NOTE_EMPTY", "내용을 입력하세요.")
        if len(body) > MAX_NOTE_CHARS:
            raise IngestError(413, "NOTE_TOO_LARGE", "내용이 너무 깁니다.")
        if base_version_id != target.current_version_id:
            raise IngestError(
                409,
                "VERSION_CONFLICT",
                "다른 곳에서 먼저 저장된 버전이 있습니다. 새로 불러온 뒤 다시 저장하세요.",
            )
        old_body = ""
        if target.blob_sha256 and self._blobs.exists(target.blob_sha256):
            old_body = self._blobs.path_of(target.blob_sha256).read_text("utf-8", errors="replace")
        new_title = (title or "").strip()[:MAX_TITLE_CHARS] if title is not None else None
        title_changed = (
            new_title is not None
            and new_title != (target.user_title or "")
            and (bool(new_title) or target.user_title is not None)
        )
        if old_body == body and not title_changed:
            return {
                "version_id": str(target.current_version_id),
                "version_no": target.version_no,
                "changed": False,
            }
        stored = self._blobs.put([body.encode("utf-8")])
        new = NewVersion(
            item_id=item_id,
            base_version_id=base_version_id,
            version_id=uuid4(),
            job_id=uuid4(),
            blob_sha256=stored.sha256,
            blob_size=stored.size_bytes,
            blob_mime="text/markdown",
            blob_storage_path=stored.storage_path,
            system_title=title_from_text(body),
            user_title=(new_title or None) if title_changed else target.user_title,
            title_changed=title_changed,
            before_preview=preview(old_body),
            after_preview=preview(body),
        )
        try:
            version_no = await self._repo.save_version(new, self._clock())
        except VersionConflict as exc:
            raise IngestError(
                409,
                "VERSION_CONFLICT",
                "다른 곳에서 먼저 저장된 버전이 있습니다. 새로 불러온 뒤 다시 저장하세요.",
            ) from exc
        self._queue.enqueue(new.job_id, "extract")
        return {
            "version_id": str(new.version_id),
            "version_no": version_no,
            "job_id": str(new.job_id),
            "changed": True,
        }

    async def restore_version(self, item_id: UUID, version_id: UUID) -> dict[str, Any]:
        """이력 탭에서 이전 버전 복원 (FR-EDT-004): 옛 버전의 원본을 가리키는 새 버전을 만들고 다시 처리한다.
        복원도 새 버전·새 이력으로 남는다. 옛 버전과 지금 버전은 그대로 보존된다."""
        target = await self._target(item_id)
        versions = await self._repo.versions(item_id)
        old = next((v for v in versions if v["id"] == str(version_id)), None)
        if old is None or not old["sha256"]:
            raise IngestError(404, "VERSION_NOT_FOUND", "복원할 버전을 찾을 수 없습니다.")
        if old["current"]:
            raise IngestError(409, "ALREADY_CURRENT", "이미 지금 버전입니다.")
        if not self._blobs.exists(old["sha256"]):
            raise IngestError(409, "ORIGINAL_MISSING", "이 버전의 원본이 없어 복원할 수 없습니다.")
        system_title = target.system_title
        old_body = ""
        if target.item_kind in EDITABLE_KINDS:
            old_body = self._blobs.path_of(old["sha256"]).read_text("utf-8", errors="replace")
            system_title = title_from_text(old_body)
        new = NewVersion(
            item_id=item_id,
            base_version_id=target.current_version_id,
            version_id=uuid4(),
            job_id=uuid4(),
            blob_sha256=old["sha256"],
            blob_size=old["size_bytes"],
            blob_mime=old["mime"] or "application/octet-stream",
            blob_storage_path=old["storage_path"] or "",  # 이미 blobs에 있는 원본이라 새로 넣지 않는다
            system_title=system_title,
            user_title=target.user_title,
            title_changed=False,
            before_preview=f"{target.version_no}판",
            after_preview=f"{old['version_no']}판 복원" + (f": {preview(old_body)}" if old_body else ""),
        )
        try:
            version_no = await self._repo.save_version(new, self._clock())
        except VersionConflict as exc:
            raise IngestError(
                409,
                "VERSION_CONFLICT",
                "다른 곳에서 먼저 저장된 버전이 있습니다. 새로 불러온 뒤 다시 시도하세요.",
            ) from exc
        self._queue.enqueue(new.job_id, "extract")
        return {
            "version_id": str(new.version_id),
            "version_no": version_no,
            "restored_from": old["version_no"],
        }

    async def versions(self, item_id: UUID) -> dict[str, Any]:
        await self._target(item_id)
        rows = await self._repo.versions(item_id)
        return {"versions": [{k: v for k, v in r.items() if k not in ("storage_path",)} for r in rows]}

    async def set_deleted(self, item_id: UUID, deleted: bool) -> dict[str, Any]:
        changed = await self._repo.set_deleted(item_id, deleted, self._clock())
        if changed is None:
            raise IngestError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.")
        return {"deleted": deleted, "changed": changed}

    async def save_annotation(self, item_id: UUID, body: str) -> dict[str, Any]:
        if len(body) > MAX_ANNOTATION_CHARS:
            raise IngestError(413, "ANNOTATION_TOO_LARGE", "메모가 너무 깁니다.")
        await self._target(item_id)
        changed = await self._repo.put_annotation(item_id, body, self._clock())
        return {"changed": changed}

    async def annotation(self, item_id: UUID) -> dict[str, Any]:
        await self._target(item_id)
        return await self._repo.get_annotation(item_id) or {"body": "", "updated_at": None}

    async def update_meta(
        self, item_id: UUID, title: str | None, set_title: bool, tags: list[str] | None
    ) -> dict[str, Any]:
        await self._target(item_id)
        clean_title = ((title or "").strip()[:MAX_TITLE_CHARS] or None) if set_title else None
        changed = await self._repo.update_meta(
            item_id,
            clean_title,
            set_title,
            list(clean_tags(tags)) if tags is not None else None,
            self._clock(),
        )
        return {"changed": changed}

    async def history(self, item_id: UUID) -> dict[str, Any]:
        await self._target(item_id)
        return {"entries": await self._repo.history(item_id)}
