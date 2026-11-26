"""자동 분석 저장소 (worker 동기, Phase 28)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text

from dropmyinfo.adapters.outbound.postgres.job_store import _event
from dropmyinfo.adapters.outbound.postgres.relations_store import rebuild_item_relations
from dropmyinfo.adapters.outbound.postgres.search_index import refresh_search_fields_sync
from dropmyinfo.application.analysis_runner import AnalysisJob
from dropmyinfo.domain.analysis import PROMPT_VERSION, Analysis

MAX_AI_TAGS = 5

_rel_log = logging.getLogger("dropmyinfo.relations")


def create_analysis_job_sync(
    conn: Connection, item_id: UUID, purpose: str, confirmed: bool, now: datetime
) -> UUID | None:
    """분석 작업을 만든다. 같은 자료에 대기·실행 중인 분석이 있으면 만들지 않는다."""
    row = conn.execute(
        text("SELECT current_version_id FROM items WHERE id = :i AND deleted_at IS NULL"), {"i": item_id}
    ).first()
    if row is None:
        return None
    busy = conn.execute(
        text(
            "SELECT 1 FROM jobs WHERE item_id = :i AND kind = 'ai_analyze' AND state IN ('queued','running')"
        ),
        {"i": item_id},
    ).first()
    if busy:
        return None
    job_id = uuid4()
    conn.execute(
        text(
            "INSERT INTO jobs (id, item_id, version_id, kind, state, current_step, options, created_at) "
            "VALUES (:j, :i, :v, 'ai_analyze', 'queued', 'analyze', CAST(:o AS jsonb), :now)"
        ),
        {
            "j": job_id,
            "i": item_id,
            "v": row.current_version_id,
            "o": json.dumps({"purpose": purpose, "confirmed": confirmed}),
            "now": now,
        },
    )
    conn.execute(
        text(
            "UPDATE items SET ai_state = 'AI_PENDING', processing_state = CASE WHEN processing_state = 'READY' "
            "THEN 'SEARCHABLE' ELSE processing_state END, updated_at = :now WHERE id = :i"
        ),
        {"i": item_id, "now": now},
    )
    _event(conn, "item.updated", {"item_id": str(item_id)})
    return job_id


class PgAnalysisStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def background_enabled(self) -> bool:
        with self._engine.connect() as conn:
            v = conn.execute(text("SELECT value FROM settings WHERE key = 'ai.background_analysis'")).scalar()
        return bool(v)

    def schedule_after_job(self, job_id: UUID, now: datetime) -> UUID | None:
        with self._engine.connect() as conn:
            item_id = conn.execute(
                text("SELECT item_id FROM jobs WHERE id = :j AND kind IN ('ingest','reprocess','reindex')"),
                {"j": job_id},
            ).scalar()
        return self.schedule_after_ingest(item_id, now) if item_id else None

    def schedule_after_ingest(self, item_id: UUID, now: datetime) -> UUID | None:
        """처리가 끝난 자료: 자동 분석이 켜져 있고 민감 자료가 아니면 분석 작업을 만든다 (FR-AI-009·010)."""
        if not self.background_enabled():
            return None
        with self._engine.begin() as conn:
            r = conn.execute(
                text("SELECT sensitivity, processing_state FROM items WHERE id = :i"), {"i": item_id}
            ).first()
            if (
                r is None
                or r.sensitivity == "sensitive"
                or r.processing_state not in ("READY", "SEARCHABLE", "PARTIAL_READY")
            ):
                return None
            return create_analysis_job_sync(conn, item_id, "background_analysis", False, now)

    def claim(self, job_id: UUID, now: datetime) -> AnalysisJob | None:
        with self._engine.begin() as conn:
            j = conn.execute(
                text(
                    "UPDATE jobs SET state = 'running', started_at = :now, heartbeat_at = :now, "
                    "attempt_count = attempt_count + 1 WHERE id = :j AND kind = 'ai_analyze' AND state = 'queued' "
                    "RETURNING item_id, version_id, options"
                ),
                {"j": job_id, "now": now},
            ).first()
            if j is None:
                return None
            item = conn.execute(
                text(
                    "SELECT i.display_title, i.sensitivity, v.original_name FROM items i "
                    "JOIN item_versions v ON v.id = i.current_version_id WHERE i.id = :i"
                ),
                {"i": j.item_id},
            ).one()
            chunks = [
                (r.id, r.text)
                for r in conn.execute(
                    text(
                        "SELECT id, text FROM chunks WHERE version_id = :v AND is_current ORDER BY ordinal LIMIT 60"
                    ),
                    {"v": j.version_id},
                )
            ]
        opts = dict(j.options or {})
        return AnalysisJob(
            job_id=job_id,
            item_id=j.item_id,
            version_id=j.version_id,
            purpose=str(opts.get("purpose") or "background_analysis"),
            confirmed=bool(opts.get("confirmed")),
            title=item.display_title,
            filename=item.original_name,
            sensitivity=item.sensitivity,
            chunks=chunks,
        )

    def set_ai_state(self, item_id: UUID, state: str, now: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE items SET ai_state = :s, updated_at = :now, processing_state = CASE "
                    "WHEN processing_state IN ('READY','SEARCHABLE') AND :s IN ('AI_READY','AI_NOT_REQUESTED') THEN 'READY' "
                    "WHEN processing_state = 'READY' AND :s NOT IN ('AI_READY','AI_NOT_REQUESTED') THEN 'SEARCHABLE' "
                    "ELSE processing_state END WHERE id = :i"
                ),
                {"s": state, "now": now, "i": item_id},
            )
            _event(conn, "item.updated", {"item_id": str(item_id)})

    def finish(self, job_id: UUID, state: str, message: str | None, now: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = :s, finished_at = :now, user_error_message = :m, "
                    "failed_step = CASE WHEN :s = 'failed' THEN 'analyze' ELSE failed_step END WHERE id = :j"
                ),
                {"s": state, "now": now, "m": message, "j": job_id},
            )

    def requeue(self, job_id: UUID, delay_ms: int, now: datetime) -> None:
        # heartbeat_at을 지연이 끝나는 시각으로 둔다 → reconciler가 그 전에 다시 보내지 않는다
        with self._engine.begin() as conn:
            conn.execute(
                text("UPDATE jobs SET state = 'queued', heartbeat_at = :until WHERE id = :j"),
                {"j": job_id, "until": now + timedelta(milliseconds=delay_ms)},
            )

    def record_transmission(
        self,
        job: AnalysisJob,
        chunk_count: int,
        char_count: int,
        model: str | None,
        outcome: str,
        now: datetime,
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ai_transmissions (id, purpose, item_ids, chunk_count, char_count, model_display_name, "
                    "outcome, created_at) VALUES (:id, :p, :items, :cc, :ch, :m, :o, :now)"
                ),
                {
                    "id": uuid4(),
                    "p": job.purpose,
                    "items": [job.item_id],
                    "cc": chunk_count,
                    "ch": char_count,
                    "m": model,
                    "o": outcome,
                    "now": now,
                },
            )

    def save(self, job: AnalysisJob, result: Analysis, model: str | None, now: datetime) -> None:
        """분석 결과 저장. 사용자 제목(user_title)·사용자 태그는 그대로 두고 AI 값만 바꾼다 (FR-AI-006)."""
        rows = [
            ("title", {"title": result.title}),
            ("summary_short", {"text": result.summary_short}),
            ("summary_long", {"text": result.summary_long}),
            (
                "classification",
                {"item_type": result.item_type, "domain": result.domain, "topics": result.topics},
            ),
            ("entities", {"entities": result.entities}),
        ]
        with self._engine.begin() as conn:
            for kind, value in rows:
                conn.execute(
                    text(
                        "INSERT INTO analyses (id, item_id, version_id, kind, result, model_display_name, prompt_version, "
                        "confidence, evidence_chunk_ids, created_at) VALUES (:id, :i, :v, :k, CAST(:r AS jsonb), :m, :pv, "
                        "NULL, :ev, :now)"
                    ),
                    {
                        "id": uuid4(), "i": job.item_id, "v": job.version_id, "k": kind,
                        "r": json.dumps(value, ensure_ascii=False), "m": model, "pv": PROMPT_VERSION,
                        "ev": result.evidence_chunk_ids if kind == "entities" else [c for c, _ in job.chunks[:20]], "now": now,
                    },
                )  # fmt: skip
            conn.execute(
                text(
                    "UPDATE items SET ai_title = NULLIF(:t, ''), domain_label = :d, ai_state = 'AI_READY', "
                    "processing_state = CASE WHEN processing_state = 'SEARCHABLE' THEN 'READY' ELSE processing_state END, "
                    "updated_at = :now WHERE id = :i"
                ),
                {"t": result.title, "d": result.domain, "now": now, "i": job.item_id},
            )
            # AI 태그만 바꾼다 (사용자 태그 origin='user'는 그대로)
            conn.execute(
                text("DELETE FROM item_tags WHERE item_id = :i AND origin = 'ai'"), {"i": job.item_id}
            )
            for tag in result.topics[:MAX_AI_TAGS]:
                conn.execute(
                    text("INSERT INTO tags (id, name) VALUES (:id, :n) ON CONFLICT (name) DO NOTHING"),
                    {"id": uuid4(), "n": tag},
                )
                conn.execute(
                    text(
                        "INSERT INTO item_tags (item_id, tag_id, origin) SELECT :i, t.id, 'ai' FROM tags t "
                        "WHERE t.name = :n ON CONFLICT DO NOTHING"
                    ),
                    {"i": job.item_id, "n": tag},
                )
            refresh_search_fields_sync(conn, job.item_id)
            try:
                with conn.begin_nested():  # 관계 생성 실패가 분석 저장을 막지 않게
                    rebuild_item_relations(conn, job.item_id, now)
            except Exception:
                _rel_log.warning("관계 재생성 실패", exc_info=True)
            conn.execute(
                text("UPDATE jobs SET state = 'succeeded', finished_at = :now WHERE id = :j"),
                {"now": now, "j": job.job_id},
            )
            _event(conn, "item.updated", {"item_id": str(job.item_id)})
            _event(
                conn,
                "job.updated",
                {"job_id": str(job.job_id), "item_id": str(job.item_id), "state": "succeeded"},
            )
