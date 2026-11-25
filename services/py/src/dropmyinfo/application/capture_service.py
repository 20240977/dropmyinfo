"""직접 작성 메모와 URL 접수 (구현설계서 15.2, FR-ING-004·005, FR-EDT-006)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from dropmyinfo.application.ports.blob_store import BlobStore
from dropmyinfo.application.ports.ingest import IngestRepository, JobQueue, NewItem
from dropmyinfo.application.upload_service import IngestError
from dropmyinfo.domain.item import FormatCluster, ItemKind, title_from_text

MAX_NOTE_CHARS = 1_000_000
MAX_TAGS = 20


def normalize_url(raw: str) -> str:
    url = raw.strip()
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise IngestError(422, "URL_INVALID", "http:// 또는 https:// 로 시작하는 주소를 입력하세요.")
    if len(url) > 4096:
        raise IngestError(422, "URL_INVALID", "주소가 너무 깁니다.")
    host = parts.hostname or ""
    return parts._replace(
        scheme=parts.scheme.lower(), netloc=parts.netloc.lower() if host else parts.netloc
    ).geturl()


def clean_tags(tags: list[str]) -> tuple[str, ...]:
    out: list[str] = []
    for t in tags:
        v = " ".join(t.split())[:40]
        if v and v not in out:
            out.append(v)
    return tuple(out[:MAX_TAGS])


class CaptureService:
    def __init__(
        self, repo: IngestRepository, blobs: BlobStore, queue: JobQueue, clock: Callable[[], datetime]
    ) -> None:
        self._repo = repo
        self._blobs = blobs
        self._queue = queue
        self._clock = clock

    async def create_note(self, title: str | None, body: str, tags: list[str]) -> dict[str, Any]:
        if not body.strip():
            raise IngestError(422, "NOTE_EMPTY", "메모 내용을 입력하세요.")
        if len(body) > MAX_NOTE_CHARS:
            raise IngestError(413, "NOTE_TOO_LARGE", "메모가 너무 깁니다.")
        data = body.encode("utf-8")
        stored = self._blobs.put([data])
        user_title = (title or "").strip()[:200] or None
        new = NewItem(
            item_id=uuid4(),
            version_id=uuid4(),
            job_id=uuid4(),
            item_kind=ItemKind.NOTE.value,
            ext="NOTE",
            format_cluster=FormatCluster.NOTES.value,
            system_title=title_from_text(body),
            original_name="직접 작성한 메모",
            relative_path="직접 작성한 메모",
            source_modified_at=None,
            blob_sha256=stored.sha256,
            blob_size=stored.size_bytes,
            blob_mime="text/markdown",
            blob_storage_path=stored.storage_path,
            source_id=None,
            url=None,
            processing_state="STORED",
            job_step="extract",
            tags=clean_tags(tags),
            created_by="user",
            user_title=user_title,
        )
        await self._repo.create_item(new, self._clock())
        self._queue.enqueue(new.job_id, "extract")
        return {"item_id": str(new.item_id), "job_id": str(new.job_id)}

    async def create_url(self, raw_url: str) -> dict[str, Any]:
        url = normalize_url(raw_url)
        data = url.encode("utf-8")
        sha = hashlib.sha256(data).hexdigest()
        existing = await self._repo.find_by_sha([sha], None, {})
        if sha in existing:
            # 같은 URL 재입력: 새로 만들지 않고 알려 준다 (FR-ING-009)
            return {"item_id": str(existing[sha].item_id), "job_id": None, "duplicate": True}
        stored = self._blobs.put([data], sha)
        host = urlsplit(url).hostname or url
        new = NewItem(
            item_id=uuid4(),
            version_id=uuid4(),
            job_id=uuid4(),
            item_kind=ItemKind.URL.value,
            ext="URL",
            format_cluster=FormatCluster.OTHER.value,
            system_title=host.removeprefix("www."),
            original_name=url,
            relative_path=url,
            source_modified_at=None,
            blob_sha256=stored.sha256,
            blob_size=stored.size_bytes,
            blob_mime="text/uri-list",
            blob_storage_path=stored.storage_path,
            source_id=None,
            url=url,
            processing_state="STORED",
            job_step="extract",
            created_by="user",
        )
        await self._repo.create_item(new, self._clock())
        self._queue.enqueue(new.job_id, "extract")
        return {"item_id": str(new.item_id), "job_id": str(new.job_id), "duplicate": False}
