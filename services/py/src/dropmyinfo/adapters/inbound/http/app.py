"""FastAPI 앱 생성. Phase 5에서 게이트·보안 미들웨어를 추가한다."""

from __future__ import annotations

from fastapi import FastAPI

from dropmyinfo import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="DropMyInfo API", version=__version__, docs_url=None, redoc_url=None)

    @app.get("/api/v1/system/health")
    async def health() -> dict[str, str]:
        return {"status": "ready", "version": __version__}

    return app
