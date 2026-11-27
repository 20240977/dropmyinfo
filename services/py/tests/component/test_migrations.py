"""마이그레이션 적용·롤백 왕복 (NFR-MNT-003)."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from dropmyinfo.bootstrap.migrate import downgrade, run_migrations

pytestmark = pytest.mark.component

EXPECTED = {
    "installation", "sources", "blobs", "items", "item_versions", "item_sources", "content_blocks", "chunks",
    "chunk_embeddings", "item_search_fields", "analyses", "tags", "item_tags", "user_annotations", "revisions",
    "relations", "jobs", "job_step_outputs", "uploads", "answers", "assistant_plans", "assistant_runs",
    "assistant_run_items", "ai_transmissions", "settings", "events", "usage_events", "graph_entities",
}  # fmt: skip


async def _tables(url: str) -> set[str]:
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        rows = await conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
        names = {r[0] for r in rows}
    await engine.dispose()
    return names - {"alembic_version"}


def test_upgrade_downgrade_roundtrip(pg_url: str) -> None:
    run_migrations(pg_url)
    assert asyncio.run(_tables(pg_url)) == EXPECTED
    downgrade(pg_url)
    assert asyncio.run(_tables(pg_url)) == set()
    run_migrations(pg_url)
    assert asyncio.run(_tables(pg_url)) == EXPECTED


def test_display_title_prefers_user_then_ai(pg_url: str) -> None:
    run_migrations(pg_url)

    async def scenario() -> list[str]:
        engine = create_async_engine(pg_url)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO items (id,item_kind,format_cluster,ext,system_title,processing_state,saved_at,updated_at)"
                    " VALUES (gen_random_uuid(),'note','notes','NOTE','시스템','RECEIVED',now(),now())"
                )
            )
            r1 = (await conn.execute(text("SELECT display_title FROM items"))).scalar_one()
            await conn.execute(text("UPDATE items SET ai_title='AI 제목'"))
            r2 = (await conn.execute(text("SELECT display_title FROM items"))).scalar_one()
            await conn.execute(text("UPDATE items SET user_title='내 제목'"))
            r3 = (await conn.execute(text("SELECT display_title FROM items"))).scalar_one()
            await conn.execute(text("DELETE FROM items"))
        await engine.dispose()
        return [r1, r2, r3]

    assert asyncio.run(scenario()) == ["시스템", "AI 제목", "내 제목"]


def test_invalid_processing_state_rejected(pg_url: str) -> None:
    run_migrations(pg_url)

    async def scenario() -> None:
        engine = create_async_engine(pg_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO items (id,item_kind,format_cluster,ext,system_title,processing_state,saved_at,updated_at)"
                        " VALUES (gen_random_uuid(),'note','notes','NOTE','x','DONE',now(),now())"
                    )
                )
        finally:
            await engine.dispose()

    with pytest.raises(Exception, match="check constraint"):
        asyncio.run(scenario())
