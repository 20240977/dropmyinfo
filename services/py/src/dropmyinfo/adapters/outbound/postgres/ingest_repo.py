"""수집 저장소 PostgreSQL 어댑터."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from dropmyinfo.adapters.outbound.postgres.usage_store import USAGE_INSERT, usage_params
from dropmyinfo.application.ports.ingest import ExistingMatch, NewItem, UploadRecord


async def add_event(conn: AsyncConnection, type_: str, payload: dict[str, Any]) -> None:
    """상태 변경과 같은 트랜잭션에서 이벤트를 기록한다 (구현설계서 8.4)."""
    await conn.execute(
        text("INSERT INTO events (type, payload) VALUES (:t, CAST(:p AS jsonb))"),
        {"t": type_, "p": json.dumps(payload, ensure_ascii=False, default=str)},
    )


async def _mark_upload(conn: Any, upload_id: UUID | None, result: dict[str, Any]) -> None:
    if upload_id is not None:
        await conn.execute(
            text("UPDATE uploads SET state = 'completed', result = CAST(:r AS jsonb) WHERE id = :id"),
            {"id": upload_id, "r": json.dumps(result)},
        )


class PgIngestRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create_source(self, source_id: UUID, kind: str, display_name: str, now: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO sources (id, kind, display_name, created_at) VALUES (:id, :k, :n, :now)"),
                {"id": source_id, "k": kind, "n": display_name, "now": now},
            )

    async def list_sources(self) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT id, kind, display_name, last_scanned_at, file_count, created_at FROM sources "
                    "ORDER BY COALESCE(last_scanned_at, created_at) DESC"
                )
            )
            return [dict(r._mapping) for r in rows]

    async def touch_source(self, source_id: UUID, file_count: int, now: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE sources SET last_scanned_at = :now, file_count = :c WHERE id = :id"),
                {"id": source_id, "c": file_count, "now": now},
            )

    async def find_by_sha(
        self, sha256s: list[str], source_id: UUID | None, paths: dict[str, str]
    ) -> dict[str, ExistingMatch]:
        if not sha256s:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT DISTINCT ON (v.blob_sha256) v.blob_sha256 AS sha, i.id AS item_id,
                      EXISTS (SELECT 1 FROM item_sources s
                              WHERE s.item_id = i.id AND s.source_id = :src) AS same_source
                    FROM item_versions v JOIN items i ON i.current_version_id = v.id
                    WHERE v.blob_sha256 = ANY(:shas) AND i.deleted_at IS NULL
                    ORDER BY v.blob_sha256, i.saved_at
                    """
                ),
                {"shas": sha256s, "src": source_id},
            )
            return {r.sha: ExistingMatch(item_id=r.item_id, same_source=bool(r.same_source)) for r in rows}

    async def create_upload(self, rec: UploadRecord, now: datetime, expires_at: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO uploads (id, sha256, size_bytes, filename, relative_path, source_id,
                      source_modified_at, part_size, state, duplicate_policy, created_at, expires_at)
                    VALUES (:id, :sha, :size, :fn, :rp, :src, :smod, :ps, 'open', :dp, :now, :exp)
                    """
                ),
                {
                    "id": rec.id,
                    "sha": rec.sha256,
                    "size": rec.size_bytes,
                    "fn": rec.filename,
                    "rp": rec.relative_path,
                    "src": rec.source_id,
                    "smod": rec.source_modified_at,
                    "ps": rec.part_size,
                    "dp": rec.duplicate_policy,
                    "now": now,
                    "exp": expires_at,
                },
            )

    async def get_upload(self, upload_id: UUID) -> UploadRecord | None:
        async with self._engine.connect() as conn:
            r = (await conn.execute(text("SELECT * FROM uploads WHERE id = :id"), {"id": upload_id})).first()
        if r is None:
            return None
        m = r._mapping
        return UploadRecord(
            id=m["id"],
            sha256=m["sha256"],
            size_bytes=m["size_bytes"],
            filename=m["filename"],
            relative_path=m["relative_path"],
            source_id=m["source_id"],
            source_modified_at=m["source_modified_at"],
            part_size=m["part_size"],
            received_parts=tuple(sorted(m["received_parts"] or [])),
            state=m["state"],
            duplicate_policy=m["duplicate_policy"],
            result=m["result"],
        )

    async def add_part(self, upload_id: UUID, part: int) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE uploads SET received_parts = ARRAY(SELECT DISTINCT unnest(received_parts || :n) "
                    "ORDER BY 1) WHERE id = :id"
                ),
                {"id": upload_id, "n": [part]},
            )

    async def finish_upload(self, upload_id: UUID, state: str, result: dict[str, Any] | None) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE uploads SET state = :s, result = CAST(:r AS jsonb) WHERE id = :id"),
                {"id": upload_id, "s": state, "r": json.dumps(result) if result else None},
            )

    async def create_item(
        self, new: NewItem, now: datetime, *, upload_id: UUID | None = None, dedupe: bool = False
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            if upload_id is not None:
                # 같은 업로드의 완료 요청이 동시에·다시 와도 한 번만 만든다 (Phase 44)
                row = (
                    await conn.execute(
                        text("SELECT state, result FROM uploads WHERE id = :id FOR UPDATE"), {"id": upload_id}
                    )
                ).first()
                if row is not None and row.state == "completed" and row.result:
                    return dict(row.result)
            if dedupe:
                # 같은 내용을 두 곳에서 동시에 올려도 자료는 하나 (해시 단위 트랜잭션 잠금)
                await conn.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:sha, 0))"), {"sha": new.blob_sha256}
                )
                existing = (
                    await conn.execute(
                        text(
                            "SELECT i.id FROM item_versions v JOIN items i ON i.current_version_id = v.id "
                            "WHERE v.blob_sha256 = :sha AND i.deleted_at IS NULL ORDER BY i.saved_at LIMIT 1"
                        ),
                        {"sha": new.blob_sha256},
                    )
                ).first()
                if existing is not None:
                    if new.source_id:
                        await conn.execute(
                            text(
                                "INSERT INTO item_sources (item_id, source_id, relative_path, url, first_seen_at) "
                                "VALUES (:id, :src, :rp, :url, :now) "
                                "ON CONFLICT (item_id, source_id, relative_path) DO UPDATE SET missing_at = NULL"
                            ),
                            {
                                "id": existing.id,
                                "src": new.source_id,
                                "rp": new.relative_path or new.original_name,
                                "url": new.url,
                                "now": now,
                            },
                        )
                    dup = {"item_id": str(existing.id), "job_id": None, "duplicate": True}
                    await _mark_upload(conn, upload_id, dup)
                    return dup
            await conn.execute(
                text(
                    """
                    INSERT INTO blobs (sha256, size_bytes, mime, storage_path, verified_at)
                    VALUES (:sha, :size, :mime, :path, :now) ON CONFLICT (sha256) DO NOTHING
                    """
                ),
                {
                    "sha": new.blob_sha256,
                    "size": new.blob_size,
                    "mime": new.blob_mime,
                    "path": new.blob_storage_path,
                    "now": now,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO items (id, item_kind, format_cluster, ext, system_title, user_title, current_version_id,
                      processing_state, ai_state, saved_at, updated_at)
                    VALUES (:id, :kind, :cluster, :ext, :title, :utitle, :vid, :state, 'AI_NOT_REQUESTED', :now, :now)
                    """
                ),
                {
                    "id": new.item_id,
                    "kind": new.item_kind,
                    "cluster": new.format_cluster,
                    "ext": new.ext,
                    "title": new.system_title,
                    "utitle": new.user_title,
                    "vid": new.version_id,
                    "state": new.processing_state,
                    "now": now,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO item_versions (id, item_id, version_no, blob_sha256, original_name, relative_path,
                      source_modified_at, created_by, created_at)
                    VALUES (:vid, :id, 1, :sha, :name, :rp, :smod, :by, :now)
                    """
                ),
                {
                    "vid": new.version_id,
                    "id": new.item_id,
                    "sha": new.blob_sha256,
                    "name": new.original_name,
                    "rp": new.relative_path,
                    "smod": new.source_modified_at,
                    "by": new.created_by,
                    "now": now,
                },
            )
            if new.source_id:
                await conn.execute(
                    text(
                        "INSERT INTO item_sources (item_id, source_id, relative_path, url, first_seen_at) "
                        "VALUES (:id, :src, :rp, :url, :now) ON CONFLICT DO NOTHING"
                    ),
                    {
                        "id": new.item_id,
                        "src": new.source_id,
                        "rp": new.relative_path or new.original_name,
                        "url": new.url,
                        "now": now,
                    },
                )
            for tag in new.tags:
                await conn.execute(
                    text(
                        "INSERT INTO tags (id, name) VALUES (gen_random_uuid(), :n) ON CONFLICT (name) DO NOTHING"
                    ),
                    {"n": tag},
                )
                await conn.execute(
                    text(
                        "INSERT INTO item_tags (item_id, tag_id, origin) SELECT :id, t.id, 'user' FROM tags t "
                        "WHERE t.name = :n ON CONFLICT DO NOTHING"
                    ),
                    {"id": new.item_id, "n": tag},
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO jobs (id, item_id, version_id, kind, state, current_step, created_at)
                    VALUES (:jid, :id, :vid, 'ingest', 'queued', :step, :now)
                    """
                ),
                {
                    "jid": new.job_id,
                    "id": new.item_id,
                    "vid": new.version_id,
                    "step": new.job_step,
                    "now": now,
                },
            )
            await add_event(conn, "item.updated", {"item_id": new.item_id, "state": new.processing_state})
            await add_event(
                conn, "job.updated", {"job_id": new.job_id, "item_id": new.item_id, "state": "queued"}
            )
            result = {"item_id": str(new.item_id), "job_id": str(new.job_id), "duplicate": False}
            await conn.execute(
                USAGE_INSERT, usage_params("ingest_started", {"ext": new.ext, "kind": new.item_kind}, now)
            )
            await _mark_upload(conn, upload_id, result)
            return result

    async def add_item_source(
        self, item_id: UUID, source_id: UUID, relative_path: str, url: str | None, now: datetime
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO item_sources (item_id, source_id, relative_path, url, first_seen_at) "
                    "VALUES (:id, :src, :rp, :url, :now) "
                    "ON CONFLICT (item_id, source_id, relative_path) DO UPDATE SET missing_at = NULL"
                ),
                {"id": item_id, "src": source_id, "rp": relative_path, "url": url, "now": now},
            )

    async def expired_uploads(self, now: datetime) -> list[UUID]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT id FROM uploads WHERE state = 'open' AND expires_at < :now"), {"now": now}
            )
            return [r.id for r in rows]

    async def mark_seen(self, source_id: UUID, relative_paths: list[str], now: datetime) -> int:
        """다시 스캔: 이번에 보이지 않은 출처 경로에 missing_at을 기록한다. 내부 복사본은 그대로 둔다."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE item_sources SET missing_at = NULL "
                    "WHERE source_id = :src AND relative_path = ANY(:paths)"
                ),
                {"src": source_id, "paths": relative_paths},
            )
            res = await conn.execute(
                text(
                    "UPDATE item_sources SET missing_at = :now WHERE source_id = :src AND missing_at IS NULL "
                    "AND NOT (relative_path = ANY(:paths))"
                ),
                {"src": source_id, "paths": relative_paths, "now": now},
            )
            return int(res.rowcount or 0)
