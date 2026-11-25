"""셸 공통 수치 (사이드바 배지·연결 자료 카드·홈 현재 세션)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/v1")


@router.get("/overview")
async def overview(request: Request) -> dict[str, Any]:
    result: dict[str, Any] = await request.app.state.ctx.service("read_models").overview()
    return result
