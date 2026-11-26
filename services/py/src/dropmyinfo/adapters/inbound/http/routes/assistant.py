"""컴퓨터 비서 API (구현설계서 7.5·13, FR-AST-001~003·008).

interpret는 분류만 하고, plans는 대상 목록과 지문을 만들 뿐 파일을 건드리지 않는다.
실제 복사는 브라우저가 사용자가 고른 폴더에 하고(Phase 35), 서버는 승인·기록만 한다.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.application.assistant_service import AssistantError

router = APIRouter(prefix="/api/v1")


def svc(request: Request) -> Any:
    return request.app.state.ctx.service("assistant")


async def _guard(coro: Any) -> Any:
    try:
        return await coro
    except AssistantError as exc:
        raise ApiError(exc.status, exc.code, exc.message, False) from exc


class InterpretIn(BaseModel):
    text: str = Field(max_length=2000)


class PlanIn(BaseModel):
    intent: Literal["organize_copy"]
    topic: str = Field(min_length=1, max_length=200)


class ApproveIn(BaseModel):
    plan_hash: str = Field(min_length=64, max_length=64)
    destination_label: str = Field(default="", max_length=200)


@router.post("/assistant/interpret")
async def interpret(request: Request, body: InterpretIn) -> dict[str, Any]:
    result: dict[str, Any] = svc(request).interpret(body.text)
    return result


@router.post("/assistant/plans", status_code=201)
async def create_plan(request: Request, body: PlanIn) -> dict[str, Any]:
    result: dict[str, Any] = await _guard(svc(request).create_plan(body.intent, body.topic))
    return result


@router.get("/assistant/plans/{plan_id}")
async def get_plan(request: Request, plan_id: UUID) -> dict[str, Any]:
    result: dict[str, Any] = await _guard(svc(request).get_plan(plan_id))
    return result


@router.post("/assistant/plans/{plan_id}/approve")
async def approve_plan(request: Request, plan_id: UUID, body: ApproveIn) -> dict[str, Any]:
    """지문이 맞고 대상 자료가 그대로일 때만 승인한다. 바뀌었으면 409 PLAN_HASH_MISMATCH."""
    result: dict[str, Any] = await _guard(
        svc(request).approve(plan_id, body.plan_hash, body.destination_label)
    )
    return result


# --- 정리 복사 실행 기록 (Phase 35) ---


class ResultIn(BaseModel):
    item_id: UUID
    status: Literal["copied", "skipped_same", "failed"]
    written_name: str | None = Field(default=None, max_length=255)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    error_code: str | None = Field(default=None, max_length=60)


@router.get("/assistant/runs/{run_id}")
async def get_run(request: Request, run_id: UUID) -> dict[str, Any]:
    result: dict[str, Any] = await _guard(svc(request).get_run(run_id))
    return result


@router.post("/assistant/runs/{run_id}/results", status_code=204)
async def run_result(request: Request, run_id: UUID, body: ResultIn) -> None:
    """브라우저가 파일 하나를 쓰거나(copied) 같은 파일이 이미 있거나(skipped_same) 실패(failed)했을 때 보고한다."""
    await _guard(
        svc(request).record_result(
            run_id, body.item_id, body.status, body.written_name, body.sha256, body.error_code
        )
    )


@router.post("/assistant/runs/{run_id}/complete")
async def complete_run(request: Request, run_id: UUID) -> dict[str, Any]:
    """결과를 모아 completed·partial·failed로 닫는다. 실패 항목은 같은 run_key로 다시 시도할 수 있다."""
    result: dict[str, Any] = await _guard(svc(request).complete_run(run_id))
    return result
