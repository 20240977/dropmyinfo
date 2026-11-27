"""worker용 동기 작업 저장소 (psycopg). 상태 변경과 이벤트를 같은 트랜잭션에 기록한다."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, create_engine, text

from dropmyinfo.adapters.outbound.postgres.usage_store import USAGE_INSERT, usage_params
from dropmyinfo.application.ports.pipeline import JobInfo


def sync_engine(async_url: str) -> Engine:
    url = async_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")
    return create_engine(url, pool_size=6, max_overflow=4, pool_pre_ping=True)


def _event(conn: Connection, type_: str, payload: dict[str, Any]) -> None:
    conn.execute(
        text("INSERT INTO events (type, payload) VALUES (:t, CAST(:p AS jsonb))"),
        {"t": type_, "p": json.dumps(payload, ensure_ascii=False, default=str)},
    )


_JOB_SELECT = """
SELECT j.id, j.item_id, j.version_id, j.kind, j.state, j.current_step, j.attempt_count, j.options,
       i.processing_state, i.ai_state, i.item_kind, i.ext,
       COALESCE(b.mime, 'application/octet-stream') AS mime, v.blob_sha256, v.original_name
FROM jobs j
JOIN items i ON i.id = j.item_id
JOIN item_versions v ON v.id = j.version_id
LEFT JOIN blobs b ON b.sha256 = v.blob_sha256
WHERE j.id = :id
"""


class PgJobStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def claim(self, job_id: UUID, now: datetime, stale_before: datetime) -> JobInfo | None:
        with self._engine.begin() as conn:
            claimed = conn.execute(
                text(
                    """
                    UPDATE jobs SET state = 'running', heartbeat_at = :now, started_at = COALESCE(started_at, :now),
                      attempt_count = attempt_count + 1
                    WHERE id = :id AND (state = 'queued'
                      OR (state = 'running' AND (heartbeat_at IS NULL OR heartbeat_at < :stale)))
                    RETURNING id
                    """
                ),
                {"id": job_id, "now": now, "stale": stale_before},
            ).first()
            if claimed is None:
                return None
            r = conn.execute(text(_JOB_SELECT), {"id": job_id}).one()._mapping
            _event(conn, "job.updated", {"job_id": job_id, "item_id": r["item_id"], "state": "running"})
        return JobInfo(
            id=r["id"],
            item_id=r["item_id"],
            version_id=r["version_id"],
            kind=r["kind"],
            state="running",
            current_step=r["current_step"],
            attempt_count=r["attempt_count"],
            options=dict(r["options"] or {}),
            processing_state=r["processing_state"],
            ai_state=r["ai_state"],
            item_kind=r["item_kind"],
            ext=r["ext"],
            mime=r["mime"],
            blob_sha256=r["blob_sha256"],
            original_name=r["original_name"],
        )

    def heartbeat(self, job_id: UUID, now: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text("UPDATE jobs SET heartbeat_at = :now WHERE id = :id AND state = 'running'"),
                {"id": job_id, "now": now},
            )

    def is_cancelled(self, job_id: UUID) -> bool:
        with self._engine.connect() as conn:
            state = conn.execute(text("SELECT state FROM jobs WHERE id = :id"), {"id": job_id}).scalar()
        return state == "cancelled"

    def step_done(self, version_id: UUID, step: str, processor_version: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT output_ref FROM job_step_outputs WHERE version_id = :v AND step = :s "
                    "AND processor_version = :p"
                ),
                {"v": version_id, "s": step, "p": processor_version},
            ).first()
        return dict(row[0]) if row else None

    def record_step(
        self, version_id: UUID, step: str, processor_version: str, output_ref: dict[str, Any], now: datetime
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO job_step_outputs (version_id, step, processor_version, output_ref, created_at) "
                    "VALUES (:v, :s, :p, CAST(:o AS jsonb), :now) ON CONFLICT DO NOTHING"
                ),
                {"v": version_id, "s": step, "p": processor_version, "o": json.dumps(output_ref), "now": now},
            )

    def move(
        self,
        job: JobInfo,
        *,
        step: str,
        processing_state: str,
        now: datetime,
        progress: tuple[int, int, str] | None = None,
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET current_step = :step, heartbeat_at = :now, progress_current = :pc, "
                    "progress_total = :pt, progress_unit = :pu WHERE id = :id"
                ),
                {
                    "id": job.id,
                    "step": step,
                    "now": now,
                    "pc": progress[0] if progress else None,
                    "pt": progress[1] if progress else None,
                    "pu": progress[2] if progress else None,
                },
            )
            conn.execute(
                text("UPDATE items SET processing_state = :s, updated_at = :now WHERE id = :id"),
                {"id": job.item_id, "s": processing_state, "now": now},
            )
            _event(
                conn,
                "job.updated",
                {
                    "job_id": job.id,
                    "item_id": job.item_id,
                    "step": step,
                    "processing_state": processing_state,
                },
            )

    def finish(self, job: JobInfo, *, job_state: str, processing_state: str, now: datetime) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = :js, finished_at = :now, error_code = NULL, user_error_message = NULL, "
                    "failed_step = NULL WHERE id = :id"
                ),
                {"id": job.id, "js": job_state, "now": now},
            )
            conn.execute(
                text("UPDATE items SET processing_state = :s, updated_at = :now WHERE id = :id"),
                {"id": job.item_id, "s": processing_state, "now": now},
            )
            _event(
                conn,
                "job.updated",
                {
                    "job_id": job.id,
                    "item_id": job.item_id,
                    "state": job_state,
                    "processing_state": processing_state,
                },
            )
            _event(conn, "item.updated", {"item_id": job.item_id, "processing_state": processing_state})
            if job.kind == "ingest":
                started = conn.execute(
                    text("SELECT created_at FROM jobs WHERE id = :id"), {"id": job.id}
                ).scalar()
                ms = int((now - started).total_seconds() * 1000) if started else None
                conn.execute(
                    USAGE_INSERT,
                    usage_params(
                        "ingest_completed",
                        {"ext": job.ext, "state": processing_state, "duration_ms": ms},
                        now,
                    ),
                )

    def fail(
        self,
        job: JobInfo,
        *,
        step: str,
        processing_state: str,
        code: str,
        user_message: str,
        retryable: bool,
        now: datetime,
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = 'failed', failed_step = :step, current_step = :step, error_code = :code, "
                    "user_error_message = :msg, retryable = :r, finished_at = :now WHERE id = :id"
                ),
                {"id": job.id, "step": step, "code": code, "msg": user_message, "r": retryable, "now": now},
            )
            conn.execute(
                text("UPDATE items SET processing_state = :s, updated_at = :now WHERE id = :id"),
                {"id": job.item_id, "s": processing_state, "now": now},
            )
            _event(
                conn,
                "job.updated",
                {
                    "job_id": job.id,
                    "item_id": job.item_id,
                    "state": "failed",
                    "failed_step": step,
                    "code": code,
                },
            )
            if job.kind == "ingest":
                conn.execute(
                    USAGE_INSERT,
                    usage_params("ingest_failed", {"ext": job.ext, "step": step, "code": code}, now),
                )

    def requeue(self, job_id: UUID) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = 'queued', finished_at = NULL WHERE id = :id AND state = 'failed'"
                ),
                {"id": job_id},
            )

    def stale_jobs(
        self, now: datetime, running_before: datetime, queued_before: datetime
    ) -> list[tuple[UUID, str]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT id, current_step FROM jobs
                    WHERE (state = 'running' AND (heartbeat_at IS NULL OR heartbeat_at < :rb))
                       OR (state = 'queued' AND created_at < :qb
                           AND (heartbeat_at IS NULL OR heartbeat_at < :qb))
                    ORDER BY created_at LIMIT 200
                    """
                ),
                {"rb": running_before, "qb": queued_before},
            )
            result = [(r.id, r.current_step) for r in rows]
        if result:
            # 같은 작업을 1분 안에 다시 넣지 않도록 표시
            with self._engine.begin() as conn:
                conn.execute(
                    text("UPDATE jobs SET heartbeat_at = :now WHERE id = ANY(:ids) AND state = 'queued'"),
                    {"ids": [r[0] for r in result], "now": now},
                )
        return result
