"""AI 연결·설정·전송 통제 API (구현설계서 15장 AI, FR-OPS-002, FR-AI-008~010).

브리지(ChatGPT)가 멈춰 있어도 이 라우트의 오류는 AI 기능에만 영향을 준다. 업로드·검색 API는 브리지를 부르지 않는다.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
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


# --- 근거 기반 질문 답변 (Phase 29) ---


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    scope: Literal["all", "filter", "source", "item"] = "all"
    cluster: list[str] = Field(default_factory=list, max_length=5)
    source_id: UUID | None = None
    item_ids: list[UUID] = Field(default_factory=list, max_length=50)
    confirmed: bool = False

    def scope_dict(self) -> dict[str, Any]:
        return {
            "type": self.scope,
            "cluster": self.cluster,
            "source_id": str(self.source_id) if self.source_id else None,
            "item_ids": [str(i) for i in self.item_ids],
        }


@router.post("/ask/prepare")
async def ask_prepare(request: Request, body: AskIn) -> dict[str, Any]:
    """질문 전 근거 확정과 전송 범위 미리보기. 생성 요청은 하지 않는다."""
    ctx = request.app.state.ctx
    prep = await _ai(ctx.service("answers").prepare(body.question, body.scope_dict()))
    return {
        "evidence": prep.evidence,
        "item_ids": [str(i) for i in prep.item_ids],
        "chunk_ids": [str(c) for c in prep.chunk_ids],
        "no_evidence": prep.no_evidence,
    }


@router.post("/ask")
async def ask(request: Request, body: AskIn) -> StreamingResponse:
    """SSE: answer.started → answer.delta… → answer.completed (또는 answer.no_evidence·answer.error)."""
    ctx = request.app.state.ctx
    return await _sse(ctx.service("answers").ask(body.question, body.scope_dict(), body.confirmed))


# --- 자료 비교·답변 상세·메모 저장 (Phase 30) ---


class CompareIn(BaseModel):
    item_ids: list[UUID] = Field(min_length=2, max_length=5)
    focus: str | None = Field(default=None, max_length=500)
    confirmed: bool = False


@router.post("/compare/prepare")
async def compare_prepare(request: Request, body: CompareIn) -> dict[str, Any]:
    """비교 전 근거 확정과 전송 범위 미리보기 (FR-RAG-005). 생성 요청은 하지 않는다."""
    prep = await _ai(request.app.state.ctx.service("answers").prepare_compare(body.item_ids, body.focus))
    return {
        "evidence": prep.evidence,
        "item_ids": [str(i) for i in prep.item_ids],
        "chunk_ids": [str(c) for c in prep.chunk_ids],
        "no_evidence": prep.no_evidence,
    }


@router.post("/compare")
async def compare(request: Request, body: CompareIn) -> StreamingResponse:
    """SSE: 이벤트는 /ask와 같다. answer.completed에 자료별 인용(by_item)이 붙는다."""
    ctx = request.app.state.ctx
    return await _sse(ctx.service("answers").compare(body.item_ids, body.focus, body.confirmed))


@router.get("/answers/{answer_id}")
async def answer_detail(request: Request, answer_id: UUID) -> dict[str, Any]:
    """답변 상세: 질문·답변·근거·모델 표시명·생성 시각 (FR-RAG-007)."""
    row: dict[str, Any] = await _ai(request.app.state.ctx.service("answers").get(answer_id))
    created = row.get("created_at")
    return {**row, "created_at": created.isoformat() if created else None}


@router.post("/answers/{answer_id}/save-as-note")
async def answer_save_note(request: Request, answer_id: UUID) -> dict[str, Any]:
    """답변을 출처 링크와 함께 메모로 저장한다 (FR-RAG-006). 같은 답변은 메모 하나만 만든다."""
    ctx = request.app.state.ctx
    result: dict[str, Any] = await _ai(ctx.service("answers").save_as_note(answer_id))
    return result


async def _sse(stream: Any) -> StreamingResponse:
    try:
        first = await stream.__anext__()  # 시작 전 오류(동의·민감·미연결)는 HTTP 오류로
    except AiError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.retryable) from exc

    async def gen() -> AsyncIterator[bytes]:
        name, data = first
        yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
        async for name, data in stream:
            yield f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
