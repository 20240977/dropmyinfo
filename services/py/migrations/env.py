"""Alembic 환경: asyncpg 비동기 엔진으로 마이그레이션을 실행한다."""

from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from dropmyinfo.bootstrap.settings import get_settings


def _url() -> str:
    override = context.config.get_main_option("sqlalchemy.url")
    return override or get_settings().sqlalchemy_url()


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=None, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


async def _main() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as conn:
        await conn.run_sync(_run)
        await conn.commit()
    await engine.dispose()


asyncio.run(_main())
