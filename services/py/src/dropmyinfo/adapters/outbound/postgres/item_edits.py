"""자료 편집 저장소: 새 버전·사용자 메모·제목·태그·변경 이력 (Phase 17)."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from dropmyinfo.adapters.outbound.postgres.ingest_repo import add_event
from dropmyinfo.adapters.outbound.postgres.relations_store import rebuild_item_relations
from dropmyinfo.adapters.outbound.postgres.search_index import refresh_search_fields
from dropmyinfo.application.ports.edit import EditTarget, NewVersion, VersionConflict


async def add_revision(
    conn: AsyncConnection,
    item_id: UUID,
    field: str,
    before: Any,
    after: Any,
    now: datetime,
    actor: str = "user",
) -> None:
    await conn.execute(
        text(
            "INSERT INTO revisions (id, entity_type, entity_id, field, before_value, after_value, actor, created_at) "
            "VALUES (:id, 'item', :e, :f, CAST(:b AS jsonb), CAST(:a AS jsonb), :actor, :now)"
        ),
        {
            "id": uuid4(),
            "e": item_id,
            "f": field,
            "b": json.dumps(before, ensure_ascii=False),
            "a": json.dumps(after, ensure_ascii=False),
            "actor": actor,
            "now": now,
        },
    )


_rel_log = logging.getLogger("dropmyinfo.relations")


class PgItemEditRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def edit_target(self, item_id: UUID) -> EditTarget | None:
        async with self._engine.connect() as conn:
            r = (
                await conn.execute(
                    text(
                        "SELECT i.id, i.item_kind, i.current_version_id, v.version_no, v.blob_sha256, "
                        "v.original_name, v.relative_path, i.user_title, i.system_title FROM items i "
                        "JOIN item_versions v ON v.id = i.current_version_id "
                        "WHERE i.id = :id AND i.deleted_at IS NULL"
                    ),
                    {"id": item_id},
                )
            ).first()
        if r is None:
            return None
        return EditTarget(
            item_id=r.id,
            item_kind=r.item_kind,
            current_version_id=r.current_version_id,
            version_no=r.version_no,
            blob_sha256=r.blob_sha256,
            original_name=r.original_name,
            relative_path=r.relative_path,
            user_title=r.user_title,
            system_title=r.system_title,
        )

    async def save_version(self, new: NewVersion, now: datetime) -> int:
        async with self._engine.begin() as conn:
            cur = (
                await conn.execute(
                    text(
                        "SELECT i.current_version_id, v.version_no, v.original_name, v.relative_path, i.user_title "
                        "FROM items i JOIN item_versions v ON v.id = i.current_version_id "
                        "WHERE i.id = :id FOR UPDATE OF i"
                    ),
                    {"id": new.item_id},
                )
            ).first()
            if cur is None or cur.current_version_id != new.base_version_id:
                raise VersionConflict()
            version_no = int(cur.version_no) + 1
            await conn.execute(
                text(
                    "INSERT INTO blobs (sha256, size_bytes, mime, storage_path, verified_at) "
                    "VALUES (:sha, :size, :mime, :path, :now) ON CONFLICT (sha256) DO NOTHING"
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
                    "INSERT INTO item_versions (id, item_id, version_no, blob_sha256, original_name, relative_path, "
                    "source_modified_at, created_by, created_at) "
                    "VALUES (:vid, :id, :no, :sha, :name, :rp, NULL, 'user', :now)"
                ),
                {
                    "vid": new.version_id,
                    "id": new.item_id,
                    "no": version_no,
                    "sha": new.blob_sha256,
                    "name": cur.original_name,
                    "rp": cur.relative_path,
                    "now": now,
                },
            )
            # 새 버전 기준으로 다시 처리한다. 옛 청크는 검색에서 빠진다 (FR-EDT-007)
            await conn.execute(
                text(
                    "UPDATE items SET current_version_id = :vid, system_title = :st, user_title = :ut, "
                    "processing_state = 'STORED', local_summary = NULL, updated_at = :now WHERE id = :id"
                ),
                {
                    "vid": new.version_id,
                    "st": new.system_title,
                    "ut": new.user_title,
                    "now": now,
                    "id": new.item_id,
                },
            )
            await conn.execute(
                text("UPDATE chunks SET is_current = false WHERE item_id = :id AND version_id <> :vid"),
                {"id": new.item_id, "vid": new.version_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO jobs (id, item_id, version_id, kind, state, current_step, created_at) "
                    "VALUES (:jid, :id, :vid, 'reprocess', 'queued', 'extract', :now)"
                ),
                {"jid": new.job_id, "id": new.item_id, "vid": new.version_id, "now": now},
            )
            await add_revision(
                conn,
                new.item_id,
                "body",
                {"version_no": cur.version_no, "preview": new.before_preview},
                {"version_no": version_no, "preview": new.after_preview},
                now,
            )
            if new.title_changed:
                await add_revision(conn, new.item_id, "title", cur.user_title, new.user_title, now)
            await add_event(conn, "item.updated", {"item_id": new.item_id, "state": "STORED"})
            await add_event(
                conn, "job.updated", {"job_id": new.job_id, "item_id": new.item_id, "state": "queued"}
            )
        return version_no

    async def put_annotation(self, item_id: UUID, body: str, now: datetime) -> bool:
        async with self._engine.begin() as conn:
            before = (
                await conn.execute(
                    text("SELECT body FROM user_annotations WHERE item_id = :id FOR UPDATE"), {"id": item_id}
                )
            ).scalar()
            if (before or "") == body:
                return False
            if body:
                await conn.execute(
                    text(
                        "INSERT INTO user_annotations (item_id, body, updated_at) VALUES (:id, :b, :now) "
                        "ON CONFLICT (item_id) DO UPDATE SET body = EXCLUDED.body, updated_at = EXCLUDED.updated_at"
                    ),
                    {"id": item_id, "b": body, "now": now},
                )
            else:
                await conn.execute(text("DELETE FROM user_annotations WHERE item_id = :id"), {"id": item_id})
            await add_revision(conn, item_id, "annotation", before, body or None, now)
            await refresh_search_fields(conn, item_id)
            await conn.execute(
                text("UPDATE items SET updated_at = :now WHERE id = :id"), {"id": item_id, "now": now}
            )
            await add_event(conn, "item.updated", {"item_id": item_id})
        return True

    async def get_annotation(self, item_id: UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            r = (
                await conn.execute(
                    text("SELECT body, updated_at FROM user_annotations WHERE item_id = :id"), {"id": item_id}
                )
            ).first()
        return {"body": r.body, "updated_at": r.updated_at.isoformat()} if r else None

    async def update_meta(
        self, item_id: UUID, title: str | None, set_title: bool, tags: list[str] | None, now: datetime
    ) -> bool:
        changed = False
        async with self._engine.begin() as conn:
            if set_title:
                before = (
                    await conn.execute(
                        text("SELECT user_title FROM items WHERE id = :id FOR UPDATE"), {"id": item_id}
                    )
                ).scalar()
                if before != title:
                    await conn.execute(
                        text("UPDATE items SET user_title = :t, updated_at = :now WHERE id = :id"),
                        {"t": title, "now": now, "id": item_id},
                    )
                    await add_revision(conn, item_id, "title", before, title, now)
                    changed = True
            if tags is not None:
                rows = await conn.execute(
                    text(
                        "SELECT t.name FROM item_tags it JOIN tags t ON t.id = it.tag_id "
                        "WHERE it.item_id = :id AND it.origin = 'user' ORDER BY t.name"
                    ),
                    {"id": item_id},
                )
                before_tags = [r.name for r in rows]
                if sorted(before_tags) != sorted(tags):
                    await conn.execute(
                        text("DELETE FROM item_tags WHERE item_id = :id AND origin = 'user'"), {"id": item_id}
                    )
                    for tag in tags:
                        await conn.execute(
                            text(
                                "INSERT INTO tags (id, name) VALUES (:tid, :n) ON CONFLICT (name) DO NOTHING"
                            ),
                            {"tid": uuid4(), "n": tag},
                        )
                        await conn.execute(
                            text(
                                "INSERT INTO item_tags (item_id, tag_id, origin) SELECT :id, t.id, 'user' "
                                "FROM tags t WHERE t.name = :n ON CONFLICT DO NOTHING"
                            ),
                            {"id": item_id, "n": tag},
                        )
                    await conn.execute(
                        text("UPDATE items SET updated_at = :now WHERE id = :id"), {"id": item_id, "now": now}
                    )
                    await add_revision(conn, item_id, "tags", before_tags, sorted(tags), now)
                    changed = True
            if changed:
                await refresh_search_fields(conn, item_id)
                if tags is not None:
                    try:
                        async with conn.begin_nested():
                            await conn.run_sync(lambda c: rebuild_item_relations(c, item_id, now))
                    except Exception:
                        _rel_log.warning("관계 재생성 실패", exc_info=True)
                await add_event(conn, "item.updated", {"item_id": item_id})
        return changed

    async def versions(self, item_id: UUID) -> list[dict[str, Any]]:
        """자료의 모든 버전 (이전 버전 복원용, FR-EDT-004)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT v.id, v.version_no, v.blob_sha256, v.created_by, v.created_at, b.size_bytes, b.mime, "
                    "b.storage_path, (v.id = i.current_version_id) AS current FROM item_versions v "
                    "JOIN items i ON i.id = v.item_id LEFT JOIN blobs b ON b.sha256 = v.blob_sha256 "
                    "WHERE v.item_id = :id ORDER BY v.version_no DESC"
                ),
                {"id": item_id},
            )
            return [
                {
                    "id": str(r.id),
                    "version_no": r.version_no,
                    "sha256": r.blob_sha256,
                    "created_by": r.created_by,
                    "created_at": r.created_at.isoformat(),
                    "size_bytes": int(r.size_bytes or 0),
                    "mime": r.mime,
                    "storage_path": r.storage_path,
                    "current": bool(r.current),
                }
                for r in rows
            ]

    async def set_deleted(self, item_id: UUID, deleted: bool, now: datetime) -> bool | None:
        """앱 기록만 삭제함으로 옮기거나 되돌린다(FR-STO-007). PC 원본·내부 원본은 건드리지 않는다.
        자료가 없으면 None, 이미 그 상태면 False."""
        async with self._engine.begin() as conn:
            cur = (
                await conn.execute(
                    text("SELECT deleted_at FROM items WHERE id = :id FOR UPDATE"), {"id": item_id}
                )
            ).first()
            if cur is None:
                return None
            if (cur.deleted_at is not None) == deleted:
                return False
            await conn.execute(
                text("UPDATE items SET deleted_at = :d, updated_at = :now WHERE id = :id"),
                {"d": now if deleted else None, "now": now, "id": item_id},
            )
            # 삭제함 자료의 청크는 검색 색인(WHERE is_current 부분 색인)에서 뺀다. 빼지 않으면 큰 자료를 삭제함에
            # 넣었을 때 검색이 후보를 끝없이 걸러 내느라 수십 초 걸린다(Phase 48). 복원하면 현재 버전 청크만 되돌린다.
            await conn.execute(
                text(
                    "UPDATE chunks c SET is_current = (NOT :d AND c.version_id = i.current_version_id) "
                    "FROM items i WHERE i.id = c.item_id AND c.item_id = :id"
                ),
                {"d": deleted, "id": item_id},
            )
            await add_revision(conn, item_id, "deleted", not deleted, deleted, now)
            await add_event(conn, "item.updated", {"item_id": item_id, "deleted": deleted})
        return True

    async def history(self, item_id: UUID) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            revs = list(
                await conn.execute(
                    text(
                        "SELECT id, field, before_value, after_value, actor, created_at FROM revisions "
                        "WHERE entity_type = 'item' AND entity_id = :id ORDER BY created_at DESC, id LIMIT 200"
                    ),
                    {"id": item_id},
                )
            )
            first = (
                await conn.execute(
                    text(
                        "SELECT i.item_kind, v.created_at FROM items i JOIN item_versions v ON v.item_id = i.id "
                        "WHERE i.id = :id AND v.version_no = 1"
                    ),
                    {"id": item_id},
                )
            ).first()
        entries: list[dict[str, Any]] = [
            {
                "id": str(r.id),
                "field": r.field,
                "before": r.before_value,
                "after": r.after_value,
                "actor": r.actor,
                "at": r.created_at.isoformat(),
            }
            for r in revs
        ]
        if first is not None:
            entries.append(
                {
                    "id": "created",
                    "field": "created",
                    "before": None,
                    "after": first.item_kind,
                    "actor": "user",
                    "at": first.created_at.isoformat(),
                }
            )
        return entries
