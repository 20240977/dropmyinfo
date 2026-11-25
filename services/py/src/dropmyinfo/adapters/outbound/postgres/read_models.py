"""화면용 읽기 모델 쿼리 (구현설계서 ADR-004: 화면 전용 조회에는 포트를 두지 않는다)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

IN_PROGRESS = (
    "RECEIVED", "VALIDATING", "STORED", "EXTRACTING", "OCR_RUNNING", "NORMALIZING", "INDEXING_TEXT", "EMBEDDING",
)  # fmt: skip
ATTENTION = (
    "PARTIAL_READY",
    "RETRYABLE_FAILED",
    "PERMANENT_FAILED",
    "NEEDS_PASSWORD",
    "QUARANTINED",
    "UNSUPPORTED",
)


class ReadModels:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def overview(self) -> dict[str, Any]:
        """셸·홈·설정에서 쓰는 현재 상태 수치. 가상 값 없이 DB 실제 값만."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT
                          count(*) FILTER (WHERE deleted_at IS NULL) AS items,
                          count(*) FILTER (WHERE deleted_at IS NULL AND processing_state = ANY(:prog)) AS processing,
                          count(*) FILTER (WHERE deleted_at IS NULL AND processing_state = ANY(:att)) AS attention,
                          count(*) FILTER (WHERE deleted_at IS NOT NULL) AS trashed,
                          count(*) FILTER (WHERE deleted_at IS NULL AND EXISTS (
                              SELECT 1 FROM chunks c WHERE c.item_id = items.id AND c.is_current)) AS readable
                        FROM items
                        """
                    ),
                    {"prog": list(IN_PROGRESS), "att": list(ATTENTION)},
                )
            ).one()
            source = (
                await conn.execute(
                    text(
                        "SELECT display_name, file_count FROM sources WHERE kind = 'directory' "
                        "ORDER BY COALESCE(last_scanned_at, created_at) DESC LIMIT 1"
                    )
                )
            ).first()
            jobs = (
                await conn.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE state IN ('queued','running')) AS active, "
                        "count(*) FILTER (WHERE state = 'failed') AS failed FROM jobs"
                    )
                )
            ).one()
        return {
            "item_count": row.items,
            "processing_count": row.processing,
            "attention_count": row.attention,
            "trash_count": row.trashed,
            "readable_text_count": row.readable,
            "source_folder_name": source.display_name if source else None,
            "source_file_count": source.file_count if source else 0,
            "active_job_count": jobs.active,
            "failed_job_count": jobs.failed,
            "demo_data_count": 0,
        }
