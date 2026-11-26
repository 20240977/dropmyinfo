"""AI 연결·설정·전송 통제 API (구현설계서 15장 AI, FR-OPS-002, FR-AI-008~010).

브리지(ChatGPT)가 멈춰 있어도 이 라우트의 오류는 AI 기능에만 영향을 준다. 업로드·검색 API는 브리지를 부르지 않는다.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.application.ports.ai import AiError

router = APIRouter(prefix="/api/v1")


async def _ai(coro: Any) -> Any:
    try:
        return await coro
    except AiError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.retryable) from exc


def svc(request: Request) -> Any:
    return request.app.state.ctx.service("ai")


@router.get("/ai/status")
async def ai_status(request: Request) -> dict[str, Any]:
    result: dict[str, Any] = await svc(request).status()
    return result


@router.post("/ai/connect")
async def ai_connect(request: Request) -> dict[str, Any]:
    url = await _ai(request.app.state.ctx.service("generative_ai").connect())
    return {"authorize_url": url}


@router.delete("/ai/connection", status_code=204)
async def ai_disconnect(request: Request) -> None:
    await _ai(request.app.state.ctx.service("generative_ai").disconnect())


@router.get("/ai/models")
async def ai_models(request: Request) -> dict[str, Any]:
    result: dict[str, Any] = await _ai(request.app.state.ctx.service("generative_ai").models())
    return result


class ModelIn(BaseModel):
    slug: str = Field(min_length=1, max_length=200)


@router.put("/ai/model")
async def ai_model(request: Request, body: ModelIn) -> dict[str, Any]:
    return {"selected": await _ai(request.app.state.ctx.service("generative_ai").select_model(body.slug))}


@router.get("/ai/settings")
async def ai_settings(request: Request) -> dict[str, Any]:
    result: dict[str, Any] = await svc(request).settings()
    return result


class SettingsPatch(BaseModel):
    background_analysis: bool | None = None
    confirm_each_question: bool | None = None


@router.patch("/ai/settings")
async def ai_settings_patch(request: Request, body: SettingsPatch) -> dict[str, Any]:
    result: dict[str, Any] = await svc(request).update_settings(body.model_dump(exclude_none=True))
    return result


class PreviewIn(BaseModel):
    item_ids: list[UUID] = Field(min_length=1, max_length=500)
    chunk_ids: list[UUID] | None = Field(default=None, max_length=2000)


@router.post("/ai/preview")
async def ai_preview(request: Request, body: PreviewIn) -> dict[str, Any]:
    """DLG-EXTERNAL-001: 보낼 자료·청크·글자 수와 허용하지 않은 민감 자료."""
    p = await svc(request).preview(body.item_ids, body.chunk_ids)
    return {
        "item_count": p.item_count,
        "chunk_count": p.chunk_count,
        "char_count": p.char_count,
        "sensitive_items": p.sensitive_items,
        "allowed_sensitive_count": p.allowed_sensitive_count,
    }


@router.get("/ai/transmissions")
async def ai_transmissions(request: Request, limit: int = 50) -> dict[str, Any]:
    return {"items": await svc(request).transmissions(max(1, min(limit, 200)))}


class AllowIn(BaseModel):
    allowed: bool


@router.put("/items/{item_id}/ai-allowed")
async def item_ai_allowed(request: Request, item_id: UUID, body: AllowIn) -> dict[str, Any]:
    """민감 자료를 ChatGPT로 보내는 것을 자료별로 허용·취소 (FR-AI-010)."""
    return {"changed": await svc(request).set_ai_allowed(item_id, body.allowed)}


class AnalyzeIn(BaseModel):
    confirmed: bool = False


@router.post("/items/{item_id}/analyze", status_code=202)
async def item_analyze(request: Request, item_id: UUID, body: AnalyzeIn) -> dict[str, Any]:
    """재분석: 사용자가 전송 범위를 확인한 요청만 보낸다. 사용자 제목·태그는 유지된다 (FR-AI-006)."""
    ctx = request.app.state.ctx
    await _ai(svc(request).authorize_send("reanalysis", [item_id], None, body.confirmed))
    job_id = await ctx.service("analysis").request(item_id, "reanalysis", body.confirmed, ctx.clock())
    if job_id is None:
        return {"job_id": None, "state": "already_queued"}
    ctx.service("job_queue").enqueue(job_id, "analyze")
    return {"job_id": str(job_id), "state": "queued"}


@router.get("/items/{item_id}/analysis")
async def item_analysis(request: Request, item_id: UUID) -> dict[str, Any]:
    result: dict[str, Any] = await request.app.state.ctx.service("analysis").latest(item_id)
    return result
