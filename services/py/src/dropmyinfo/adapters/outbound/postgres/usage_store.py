"""로컬 사용 이벤트 저장 (Phase 46, PRD UI-12). 같은 트랜잭션에 붙여 쓰도록 SQL과 인자만 만든다."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from dropmyinfo.domain.usage import RETENTION_DAYS, sanitize

USAGE_INSERT = text("INSERT INTO usage_events (name, props, created_at) VALUES (:n, CAST(:p AS jsonb), :t)")


def usage_params(name: str, props: dict[str, Any], now: datetime) -> dict[str, Any]:
    return {"n": name, "p": json.dumps(sanitize(name, props)), "t": now}


class PgUsageStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def record(self, name: str, props: dict[str, Any], now: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(USAGE_INSERT, usage_params(name, props, now))

    async def summary(self, now: datetime, days: int = 30) -> dict[str, Any]:
        """최근 N일 이벤트 수와 몇 가지 비율(수집 성공률·결과 열기율·원문 도달률)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT name, count(*) AS n FROM usage_events WHERE created_at >= :since GROUP BY name"),
                {"since": now - timedelta(days=days)},
            )
            counts = {r.name: int(r.n) for r in rows}

        def ratio(a: str, b: str) -> float | None:
            return round(counts.get(a, 0) / counts[b], 3) if counts.get(b) else None

        return {
            "days": days,
            "counts": counts,
            "ingest_success_rate": ratio("ingest_completed", "ingest_started"),
            "result_open_rate": ratio("search_result_opened", "search_submitted"),
            "source_reach_rate": ratio("source_location_opened", "search_result_opened"),
        }

    async def prune(self, now: datetime) -> int:
        async with self._engine.begin() as conn:
            r = await conn.execute(
                text("DELETE FROM usage_events WHERE created_at < :cut"),
                {"cut": now - timedelta(days=RETENTION_DAYS)},
            )
            return int(r.rowcount or 0)
