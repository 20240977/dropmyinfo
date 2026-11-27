"""API 서버 진입점 (`dropmyinfo serve`): 마이그레이션 적용 후 uvicorn 실행."""

from __future__ import annotations

import os
from typing import Any

import uvicorn
from fastapi import FastAPI

from dropmyinfo.adapters.inbound.http.app import create_app
from dropmyinfo.adapters.inbound.http.logging import configure_logging
from dropmyinfo.adapters.inbound.http.routes import (
    ai,
    assistant,
    backups,
    events,
    exports,
    graph,
    ingest,
    internal,
    items,
    overview,
    processing,
    search,
    tools,
)
from dropmyinfo.bootstrap.container import build_context
from dropmyinfo.bootstrap.migrate import run_migrations
from dropmyinfo.bootstrap.settings import get_settings


def build_app() -> FastAPI:
    settings = get_settings()
    configure_logging("api", settings.log_level, settings.data_dir / "logs")
    return create_app(
        build_context(settings),
        extra_routers=(
            overview.router,
            ingest.router,
            events.router,
            items.router,
            search.router,
            graph.router,
            assistant.router,
            tools.router,
            exports.router,
            backups.router,
            processing.router,
            ai.router,
            internal.router,
        ),
    )


def wait_for_db(url: str, timeout_s: float = 90.0, interval_s: float = 2.0) -> None:
    """DB가 연결을 받을 때까지 기다린다(Phase 48). 재부팅 직후처럼 DB보다 api가 먼저 뜨면
    바로 죽고 재시작을 되풀이하던 것을 막는다. 시간 안에 안 되면 원래 오류를 그대로 낸다."""
    import time

    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import OperationalError

    engine = create_engine(url.replace("+asyncpg", "+psycopg"), pool_pre_ping=True)
    deadline = time.monotonic() + timeout_s
    try:
        while True:
            try:
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                return
            except OperationalError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(interval_s)
    finally:
        engine.dispose()


def backup_before_migration(settings: Any) -> None:
    """적용할 마이그레이션이 있고 자료가 있으면 먼저 백업한다 (구현설계서 18.3). 실패하면 시작을 멈춘다."""
    from datetime import UTC, datetime

    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect, text

    from dropmyinfo.adapters.outbound.backup import create_backup
    from dropmyinfo.bootstrap.migrate import alembic_config

    url = settings.sqlalchemy_url()
    engine = create_engine(url.replace("+asyncpg", "+psycopg"))
    try:
        with engine.connect() as conn:
            if not inspect(conn).has_table("items"):
                return  # 새 설치
            current = MigrationContext.configure(conn).get_current_revision()
            head = ScriptDirectory.from_config(alembic_config(url)).get_current_head()
            if current == head or not conn.execute(text("SELECT count(*) FROM items")).scalar():
                return
    finally:
        engine.dispose()
    info = create_backup(url, settings.data_dir, datetime.now(UTC), tag="pre-migration")
    print(f"마이그레이션 전 백업: {info['name']}")


def run_server() -> None:
    settings = get_settings()
    wait_for_db(settings.sqlalchemy_url())
    backup_before_migration(settings)
    run_migrations(settings.sqlalchemy_url())
    uvicorn.run(
        "dropmyinfo.bootstrap.server:build_app",
        factory=True,
        host=os.environ.get("DMI_API_HOST", "0.0.0.0"),  # noqa: S104 - 컨테이너 내부 전용, 호스트 공개는 web만
        port=int(os.environ.get("DMI_API_PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_config=None,
        access_log=False,
    )
