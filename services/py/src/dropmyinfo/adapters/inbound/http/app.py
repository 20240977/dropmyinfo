"""FastAPI 앱 생성 (어댑터). 의존성은 bootstrap이 AppContext로 조립해 넘긴다."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from dropmyinfo import __version__
from dropmyinfo.adapters.inbound.http.context import AppContext
from dropmyinfo.adapters.inbound.http.errors import install_error_handlers
from dropmyinfo.adapters.inbound.http.routes import system
from dropmyinfo.adapters.inbound.http.security import SecurityMiddleware


def create_app(ctx: AppContext, *, extra_routers: tuple[object, ...] = ()) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        ctx.gate_snapshot = await ctx.gate.evaluate(ctx.clock())
        yield

    app = FastAPI(
        title="DropMyInfo API", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.ctx = ctx
    install_error_handlers(app)
    app.add_middleware(SecurityMiddleware, ctx=ctx)
    app.include_router(system.router)
    for r in extra_routers:
        app.include_router(r)  # type: ignore[arg-type]
    return app
