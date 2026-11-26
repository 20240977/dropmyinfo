"""AI 설정·전송 미리보기·감사 기록 저장소 (Phase 27)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from dropmyinfo.adapters.outbound.postgres.ingest_repo import add_event
from dropmyinfo.adapters.outbound.postgres.item_edits import add_revision
from dropmyinfo.application.ai_service import SendPreview

PREFIX = "ai."


class PgAiRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get_settings(self) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(text("SELECT key, value FROM settings WHERE key LIKE 'ai.%'"))
            return {r.key[len(PREFIX) :]: r.value for r in rows}

    async def put_settings(self, values: dict[str, Any], now: datetime) -> None:
        async with self._engine.begin() as conn:
            for k, v in values.items():
                await conn.execute(
                    text(
                        "INSERT INTO settings (key, value, updated_at) VALUES (:k, CAST(:v AS jsonb), :now) "
                        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at"
                    ),
                    {"k": PREFIX + k, "v": json.dumps(v), "now": now},
                )

    async def preview(self, item_ids: list[UUID], chunk_ids: list[UUID] | None) -> SendPreview:
        async with self._engine.connect() as conn:
            if chunk_ids:
                counts = (
                    await conn.execute(
                        text(
                            "SELECT count(*) AS n, COALESCE(sum(length(text)), 0) AS chars FROM chunks "
                            "WHERE id = ANY(:c) AND item_id = ANY(:i)"
                        ),
                        {"c": chunk_ids, "i": item_ids},
                    )
                ).one()
            else:
                counts = (
                    await conn.execute(
                        text(
                            "SELECT count(*) AS n, COALESCE(sum(length(text)), 0) AS chars FROM chunks "
                            "WHERE item_id = ANY(:i) AND is_current"
                        ),
                        {"i": item_ids},
                    )
                ).one()
            sens = list(
                await conn.execute(
                    text(
                        "SELECT id, display_title, sensitivity FROM items WHERE id = ANY(:i) "
                        "AND sensitivity IN ('sensitive', 'user_allowed') ORDER BY display_title"
                    ),
                    {"i": item_ids},
                )
            )
            n_items = (
                await conn.execute(
                    text("SELECT count(*) FROM items WHERE id = ANY(:i) AND deleted_at IS NULL"),
                    {"i": item_ids},
                )
            ).scalar()
        return SendPreview(
            item_count=int(n_items or 0),
            chunk_count=int(counts.n),
            char_count=int(counts.chars),
            sensitive_items=[
                {"id": str(r.id), "title": r.display_title} for r in sens if r.sensitivity == "sensitive"
            ],
            allowed_sensitive_count=sum(1 for r in sens if r.sensitivity == "user_allowed"),
        )

    async def record(
        self,
        purpose: str,
        item_ids: list[UUID],
        chunk_count: int,
        char_count: int,
        model: str | None,
        outcome: str,
        now: datetime,
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO ai_transmissions (id, purpose, item_ids, chunk_count, char_count, model_display_name, "
                    "outcome, created_at) VALUES (:id, :p, :items, :cc, :ch, :m, :o, :now)"
                ),
                {
                    "id": uuid4(),
                    "p": purpose,
                    "items": item_ids,
                    "cc": chunk_count,
                    "ch": char_count,
                    "m": model,
                    "o": outcome,
                    "now": now,
                },
            )

    async def transmissions(self, limit: int) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT id, purpose, cardinality(item_ids) AS items, chunk_count, char_count, model_display_name, "
                    "outcome, created_at FROM ai_transmissions ORDER BY created_at DESC LIMIT :n"
                ),
                {"n": limit},
            )
            return [
                {
                    "id": str(r.id),
                    "purpose": r.purpose,
                    "item_count": r.items,
                    "chunk_count": r.chunk_count,
                    "char_count": r.char_count,
                    "model": r.model_display_name,
                    "outcome": r.outcome,
                    "at": r.created_at.isoformat(),
                }
                for r in rows
            ]

    async def set_ai_allowed(self, item_id: UUID, allowed: bool, now: datetime) -> bool:
        """민감 자료의 ChatGPT 전송 허용 여부. 민감 판정이 없는 자료는 바꾸지 않는다."""
        async with self._engine.begin() as conn:
            before = (
                await conn.execute(
                    text("SELECT sensitivity FROM items WHERE id = :i FOR UPDATE"), {"i": item_id}
                )
            ).scalar()
            after = "user_allowed" if allowed else "sensitive"
            if before not in ("sensitive", "user_allowed") or before == after:
                return False
            await conn.execute(
                text("UPDATE items SET sensitivity = :s, updated_at = :now WHERE id = :i"),
                {"s": after, "now": now, "i": item_id},
            )
            await add_revision(conn, item_id, "ai_allowed", before == "user_allowed", allowed, now)
            await add_event(conn, "item.updated", {"item_id": item_id})
        return True
