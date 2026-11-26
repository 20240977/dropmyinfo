"""작업 재시도·취소 (구현설계서 10.6, PRD UI-5.4, AC-13)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from dropmyinfo.adapters.outbound.postgres.ingest_repo import add_event
from dropmyinfo.application.ports.ingest import JobQueue
from dropmyinfo.domain.job import STEPS, steps_from
from dropmyinfo.domain.states import STEP_STATE

RETRY_METHODS = {"default", "enhance", "layout", "skip"}


class JobCommandError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


class PgJobCommands:
    def __init__(self, engine: AsyncEngine, queue: JobQueue) -> None:
        self._engine = engine
        self._queue = queue

    async def retry(self, job_id: UUID, method: str, now: datetime) -> dict[str, Any]:
        if method not in RETRY_METHODS:
            raise JobCommandError(422, "INVALID_REQUEST", "재시도 방법이 올바르지 않습니다.")
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT j.id, j.item_id, j.version_id, j.state, j.failed_step, j.current_step, "
                        "i.processing_state FROM jobs j JOIN items i ON i.id = j.item_id WHERE j.id = :id FOR UPDATE"
                    ),
                    {"id": job_id},
                )
            ).first()
            if row is None:
                raise JobCommandError(404, "NOT_FOUND", "작업을 찾을 수 없습니다.")
            if row.state in ("queued", "running"):
                return {"job_id": str(job_id), "state": row.state}  # 연타·중복 요청은 그대로 둔다
            if row.state == "succeeded" and row.processing_state != "PARTIAL_READY":
                raise JobCommandError(409, "NOTHING_TO_RETRY", "다시 처리할 실패 단계가 없습니다.")
            step = row.failed_step or ("ocr" if row.processing_state == "PARTIAL_READY" else "extract")
            if step not in STEPS:
                step = "extract"
            # 실패 단계부터: 그 단계와 이후 단계의 산출물만 다시 만든다. 앞 단계와 원본은 그대로 (AC-13)
            await conn.execute(
                text("DELETE FROM job_step_outputs WHERE version_id = :v AND step = ANY(:steps)"),
                {"v": row.version_id, "steps": list(steps_from(step))},
            )
            options = {} if method == "default" else {"retry_method": method}
            await conn.execute(
                text(
                    "UPDATE jobs SET state = 'queued', current_step = :step, failed_step = NULL, error_code = NULL, "
                    "user_error_message = NULL, finished_at = NULL, heartbeat_at = NULL, options = CAST(:o AS jsonb) "
                    "WHERE id = :id"
                ),
                {"id": job_id, "step": step, "o": json.dumps(options)},
            )
            await conn.execute(
                text("UPDATE items SET processing_state = :s, updated_at = :now WHERE id = :i"),
                {"i": row.item_id, "s": STEP_STATE[step].value, "now": now},
            )
            await add_event(
                conn, "job.updated", {"job_id": job_id, "item_id": row.item_id, "state": "queued"}
            )
        self._queue.enqueue(job_id, step)
        return {"job_id": str(job_id), "state": "queued", "retry_from_step": step}

    async def cancel(self, job_id: UUID, now: datetime) -> dict[str, Any]:
        """처리 취소. 원본은 삭제하지 않는다 (PRD UI-5.4)."""
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "UPDATE jobs SET state = 'cancelled', finished_at = :now, retryable = true, "
                        "error_code = 'CANCELLED', user_error_message = '사용자가 처리를 취소함', "
                        "failed_step = current_step WHERE id = :id AND state IN ('queued','running') "
                        "RETURNING item_id, current_step"
                    ),
                    {"id": job_id, "now": now},
                )
            ).first()
            if row is None:
                raise JobCommandError(409, "NOT_CANCELLABLE", "이미 끝났거나 취소할 수 없는 작업입니다.")
            await conn.execute(
                text(
                    "UPDATE items SET processing_state = 'RETRYABLE_FAILED', updated_at = :now WHERE id = :i"
                ),
                {"i": row.item_id, "now": now},
            )
            await add_event(
                conn, "job.updated", {"job_id": job_id, "item_id": row.item_id, "state": "cancelled"}
            )
        return {"job_id": str(job_id), "state": "cancelled"}

    async def retry_all_failed(self, now: datetime) -> dict[str, int]:
        async with self._engine.connect() as conn:
            ids = [
                r.id
                for r in await conn.execute(
                    text(
                        "SELECT DISTINCT ON (item_id) id, state, retryable FROM jobs ORDER BY item_id, created_at DESC"
                    )
                )
                if r.state in ("failed", "cancelled") and r.retryable
            ]
        for jid in ids:
            await self.retry(jid, "default", now)
        return {"retried": len(ids)}

    async def reprocess(self, item_id: UUID, now: datetime) -> dict[str, Any]:
        """재분석: 원본은 그대로 두고 현재 버전의 파생 데이터를 처음부터 다시 만든다 (FR-EXT-009)."""
        import uuid

        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT i.current_version_id, i.processing_state FROM items i WHERE i.id = :id "
                        "AND i.deleted_at IS NULL FOR UPDATE"
                    ),
                    {"id": item_id},
                )
            ).first()
            if row is None:
                raise JobCommandError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.")
            busy = (
                await conn.execute(
                    text("SELECT id FROM jobs WHERE item_id = :id AND state IN ('queued','running') LIMIT 1"),
                    {"id": item_id},
                )
            ).first()
            if busy:
                return {"job_id": str(busy.id), "state": "queued"}
            await conn.execute(
                text("DELETE FROM job_step_outputs WHERE version_id = :v"), {"v": row.current_version_id}
            )
            job_id = uuid.uuid4()
            await conn.execute(
                text(
                    "INSERT INTO jobs (id, item_id, version_id, kind, state, current_step, created_at) "
                    "VALUES (:j, :i, :v, 'reprocess', 'queued', 'extract', :now)"
                ),
                {"j": job_id, "i": item_id, "v": row.current_version_id, "now": now},
            )
            await conn.execute(
                text("UPDATE items SET processing_state = 'EXTRACTING', updated_at = :now WHERE id = :i"),
                {"i": item_id, "now": now},
            )
            await add_event(conn, "job.updated", {"job_id": job_id, "item_id": item_id, "state": "queued"})
        self._queue.enqueue(job_id, "extract")
        return {"job_id": str(job_id), "state": "queued"}

    async def reindex(
        self, now: datetime, only_missing: bool = True, item_ids: list[UUID] | None = None
    ) -> dict[str, Any]:
        """검색 색인만 다시 만든다 (index_text·embed). 원본과 추출 결과는 그대로 둔다.

        only_missing=True면 색인(청크·검색 필드)이나 임베딩이 빠진 자료만. 처리 중인 자료는 건너뛴다.
        """
        import uuid

        missing = (
            """ AND (NOT EXISTS (SELECT 1 FROM item_search_fields f WHERE f.item_id = i.id)
                 OR (EXISTS (SELECT 1 FROM content_blocks b WHERE b.version_id = i.current_version_id)
                     AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.version_id = i.current_version_id))
                 OR EXISTS (SELECT 1 FROM chunks c WHERE c.version_id = i.current_version_id AND c.is_current
                            AND NOT EXISTS (SELECT 1 FROM chunk_embeddings e WHERE e.chunk_id = c.id)))"""
            if only_missing
            else ""
        )
        async with self._engine.begin() as conn:
            rows = list(
                await conn.execute(
                    text(
                        "SELECT i.id, i.current_version_id FROM items i WHERE i.deleted_at IS NULL "  # noqa: S608 — 고정 조각만 조합
                        "AND i.processing_state IN ('READY','SEARCHABLE','PARTIAL_READY','UNSUPPORTED') "
                        "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.item_id = i.id AND j.state IN ('queued','running'))"
                        + missing
                        + (" AND i.id = ANY(CAST(:ids AS uuid[]))" if item_ids else "")
                    ),
                    {"ids": item_ids or []},
                )
            )
            jobs: list[UUID] = []
            for r in rows:
                await conn.execute(
                    text(
                        "DELETE FROM job_step_outputs WHERE version_id = :v AND step IN ('index_text','embed')"
                    ),
                    {"v": r.current_version_id},
                )
                job_id = uuid.uuid4()
                await conn.execute(
                    text(
                        "INSERT INTO jobs (id, item_id, version_id, kind, state, current_step, created_at) "
                        "VALUES (:j, :i, :v, 'reindex', 'queued', 'index_text', :now)"
                    ),
                    {"j": job_id, "i": r.id, "v": r.current_version_id, "now": now},
                )
                jobs.append(job_id)
        for job_id in jobs:
            self._queue.enqueue(job_id, "index_text")
        return {"queued": len(jobs)}
