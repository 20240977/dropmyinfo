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
from dropmyinfo.adapters.outbound.postgres.usage_store import USAGE_INSERT, usage_params
from dropmyinfo.application.ai_service import SendPreview
from dropmyinfo.domain.document import location_label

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


class PgAnalysisQueries:
    """자동 분석 결과 조회·재분석 요청 (API 비동기)."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def request(self, item_id: UUID, purpose: str, confirmed: bool, now: datetime) -> UUID | None:
        from dropmyinfo.adapters.outbound.postgres.analysis_store import create_analysis_job_sync

        async with self._engine.begin() as conn:
            result: UUID | None = await conn.run_sync(
                lambda c: create_analysis_job_sync(c, item_id, purpose, confirmed, now)
            )
            return result

    async def latest(self, item_id: UUID) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            rows = list(
                await conn.execute(
                    text(
                        "SELECT DISTINCT ON (a.kind) a.kind, a.result, a.model_display_name, a.prompt_version, a.created_at "
                        "FROM analyses a JOIN items i ON i.id = a.item_id AND a.version_id = i.current_version_id "
                        "WHERE a.item_id = :i ORDER BY a.kind, a.created_at DESC"
                    ),
                    {"i": item_id},
                )
            )
            locs = {}
            ent = next((r for r in rows if r.kind == "entities"), None)
            ids = [
                e.get("evidence_chunk_id")
                for e in (ent.result.get("entities", []) if ent else [])
                if e.get("evidence_chunk_id")
            ]
            if ids:
                for r in await conn.execute(
                    text("SELECT id, block_ids, location FROM chunks WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": ids},
                ):
                    locs[str(r.id)] = {
                        "location": dict(r.location),
                        "block_id": str(r.block_ids[0]) if r.block_ids else None,
                    }
        if not rows:
            return {"analysis": None}
        by = {r.kind: r for r in rows}
        first = max(rows, key=lambda r: r.created_at)
        entities = []
        for e in by["entities"].result.get("entities", []) if "entities" in by else []:
            loc = locs.get(e.get("evidence_chunk_id") or "")
            entities.append({**e, "evidence": loc})
        cls = by["classification"].result if "classification" in by else {}
        return {
            "analysis": {
                "title": by["title"].result.get("title") if "title" in by else None,
                "summary_short": by["summary_short"].result.get("text") if "summary_short" in by else None,
                "summary_long": by["summary_long"].result.get("text") if "summary_long" in by else None,
                "item_type": cls.get("item_type"),
                "domain": cls.get("domain"),
                "topics": cls.get("topics", []),
                "entities": entities,
                "model": first.model_display_name,
                "prompt_version": first.prompt_version,
                "created_at": first.created_at.isoformat(),
            }
        }


class PgAnswerRepository:
    """질문 답변 기록 (answers): 근거 청크를 생성 전에 저장한다 (FR-RAG-002)."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def chunk_texts(self, chunk_ids: list[str]) -> dict[str, str]:
        if not chunk_ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT id, text FROM chunks WHERE id = ANY(CAST(:ids AS uuid[])) AND is_current"),
                {"ids": chunk_ids},
            )
            return {str(r.id): r.text for r in rows}

    async def item_chunks(self, item_ids: list[str], per_item: int) -> list[dict[str, Any]]:
        """비교용: 자료마다 현재 버전의 앞부분 조각 per_item개 (삭제한 자료 제외)."""
        if not item_ids:
            return []
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT c.id, c.item_id, c.block_ids, c.location, left(c.text, 240) AS snippet, "
                    "i.display_title, i.ext FROM items i "
                    "CROSS JOIN LATERAL (SELECT * FROM chunks c WHERE c.item_id = i.id AND c.is_current "
                    "  ORDER BY c.ordinal, c.id LIMIT :n) c "
                    "WHERE i.id = ANY(CAST(:ids AS uuid[])) AND i.deleted_at IS NULL"
                ),
                {"ids": item_ids, "n": per_item},
            )
            out = []
            for r in rows:
                loc = dict(r.location)
                out.append(
                    {
                        "chunk_id": str(r.id),
                        "item_id": str(r.item_id),
                        "title": r.display_title,
                        "ext": r.ext,
                        "location": loc,
                        "location_label": location_label(loc),
                        "block_id": str(r.block_ids[0]) if r.block_ids else None,
                        "snippet": r.snippet,
                    }
                )
            return out

    async def create(
        self,
        query_hash: str,
        scope: dict[str, Any],
        state: str,
        evidence: list[UUID],
        now: datetime,
        *,
        kind: str = "ask",
        question: str | None = None,
        cards: list[dict[str, Any]] | None = None,
    ) -> UUID:
        answer_id = uuid4()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO answers (id, query_hash, scope, state, evidence_chunk_ids, created_at, "
                    "kind, question, evidence) "
                    "VALUES (:id, :h, CAST(:s AS jsonb), :st, :ev, :now, :k, :q, CAST(:cards AS jsonb))"
                ),
                {
                    "id": answer_id,
                    "h": query_hash,
                    "s": json.dumps(scope, ensure_ascii=False, default=str),
                    "st": state,
                    "ev": evidence,
                    "now": now,
                    "k": kind,
                    "q": question,
                    "cards": json.dumps(cards, ensure_ascii=False, default=str)
                    if cards is not None
                    else None,
                },
            )
            await conn.execute(
                USAGE_INSERT,
                usage_params(
                    "answer_generated", {"kind": kind, "state": state, "citations": len(evidence)}, now
                ),
            )
        return answer_id

    async def get(self, answer_id: UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            r = (
                await conn.execute(
                    text(
                        "SELECT id, kind, question, state, answer_markdown, citations, model_display_name, "
                        "created_at, evidence, note_item_id FROM answers WHERE id = :id"
                    ),
                    {"id": answer_id},
                )
            ).first()
        if r is None:
            return None
        return {
            "id": str(r.id),
            "kind": r.kind,
            "question": r.question,
            "state": r.state,
            "markdown": r.answer_markdown,
            "citations": r.citations or {},
            "model": r.model_display_name,
            "created_at": r.created_at,
            "evidence": r.evidence or [],
            "note_item_id": str(r.note_item_id) if r.note_item_id else None,
        }

    async def set_note(self, answer_id: UUID, note_item_id: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE answers SET note_item_id = :n WHERE id = :id"),
                {"n": note_item_id, "id": answer_id},
            )

    async def complete(
        self, answer_id: UUID, state: str, markdown: str | None, citations: dict[str, Any], model: str | None
    ) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE answers SET state = :st, answer_markdown = :md, citations = CAST(:c AS jsonb), "
                    "model_display_name = :m WHERE id = :id"
                ),
                {
                    "st": state,
                    "md": markdown,
                    "c": json.dumps(citations, ensure_ascii=False),
                    "m": model,
                    "id": answer_id,
                },
            )
