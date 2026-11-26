"""API 서버 진입점 (`dropmyinfo serve`): 마이그레이션 적용 후 uvicorn 실행."""

from __future__ import annotations

import os

import uvicorn
from fastapi import FastAPI

from dropmyinfo.adapters.inbound.http.app import create_app
from dropmyinfo.adapters.inbound.http.logging import configure_logging
from dropmyinfo.adapters.inbound.http.routes import (
    ai,
    assistant,
    events,
    exports,
    graph,
    ingest,
    internal,
    items,
    overview,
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
            ai.router,
            internal.router,
        ),
    )


def run_server() -> None:
    settings = get_settings()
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
