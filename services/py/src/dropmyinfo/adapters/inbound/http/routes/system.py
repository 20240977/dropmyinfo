"""시스템 라우트: 헬스, 세션(CSRF), 최초 실행 게이트 (구현설계서 6.3~6.4)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response

from dropmyinfo import __version__
from dropmyinfo.adapters.inbound.http.context import AppContext
from dropmyinfo.adapters.inbound.http.security import CSRF_COOKIE, new_csrf_token
from dropmyinfo.application.gate_service import GateSnapshot
from dropmyinfo.domain.gate import GateState

router = APIRouter(prefix="/api/v1")


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def _gate_json(snap: GateSnapshot) -> dict[str, Any]:
    return {
        "state": snap.decision.state.value,
        "reason_code": snap.decision.reason_code,
        "message": snap.decision.message,
        "data_root": snap.data_root,
        "checks": snap.checks,
    }


@router.get("/system/health")
async def health(request: Request) -> dict[str, str]:
    snap = _ctx(request).gate_snapshot
    status = "ready" if snap and snap.decision.state is GateState.READY else "gate"
    return {"status": status, "version": __version__}


@router.get("/session")
async def session(request: Request, response: Response) -> dict[str, str]:
    token = request.cookies.get(CSRF_COOKIE) or new_csrf_token()
    response.set_cookie(CSRF_COOKIE, token, httponly=False, samesite="strict", secure=False, path="/")
    return {"csrf_token": token}


@router.get("/system/gate")
async def gate(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    ctx.gate_snapshot = await ctx.gate.evaluate(ctx.clock())
    return _gate_json(ctx.gate_snapshot)


@router.post("/system/gate/confirm")
async def gate_confirm(request: Request) -> dict[str, Any]:
    ctx = _ctx(request)
    ctx.gate_snapshot = await ctx.gate.confirm(ctx.clock())
    return _gate_json(ctx.gate_snapshot)


@router.get("/system/storage")
async def storage(request: Request) -> dict[str, Any]:
    """설정 > 저장소: 데이터 루트 절대 경로(호스트 기준)와 보관 원본 수·용량 (FR-OPS-001, LOC-006)."""
    from sqlalchemy import text

    ctx: AppContext = request.app.state.ctx
    settings = ctx.service("settings")
    async with ctx.service("engine").connect() as conn:
        row = (
            await conn.execute(text("SELECT count(*) AS n, COALESCE(sum(size_bytes), 0) AS b FROM blobs"))
        ).one()
    root = settings.data_root_display or None
    if root and len(root) > 2 and root[1] == ":":
        root = root.replace("/", "\\")  # Windows 드라이브 경로는 사용자가 익숙한 형태로
    return {
        "data_root": root,
        "original_count": int(row.n),
        "original_bytes": int(row.b),
    }
