"""PostgreSQL 연결과 설치 레코드 저장소."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine


def make_engine(url: str) -> AsyncEngine:
    return create_async_engine(url, pool_size=8, max_overflow=4, pool_pre_ping=True)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker:  # type: ignore[type-arg]
    return async_sessionmaker(engine, expire_on_commit=False)


class PgInstallationRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def get(self) -> tuple[str, bool] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT id, confirmed_at FROM installation ORDER BY created_at LIMIT 1")
                )
            ).first()
        if row is None:
            return None
        return str(row[0]), row[1] is not None

    async def create(self, installation_id: UUID, created_at: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO installation (id, created_at) VALUES (:id, :at) ON CONFLICT DO NOTHING"),
                {"id": installation_id, "at": created_at},
            )

    async def confirm(self, now: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE installation SET confirmed_at = :now WHERE confirmed_at IS NULL"), {"now": now}
            )
