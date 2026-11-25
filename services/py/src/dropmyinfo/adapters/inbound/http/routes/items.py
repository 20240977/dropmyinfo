"""자료 API (구현설계서 15.2). 이후 Phase에서 목록·상세·버전·메모 등을 추가한다."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from dropmyinfo.adapters.inbound.http.errors import ApiError

router = APIRouter(prefix="/api/v1")


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=512)


@router.post("/items/{item_id}/password")
async def submit_password(request: Request, item_id: UUID, body: PasswordIn) -> dict[str, Any]:
    """암호 문서를 다시 처리한다. 비밀번호는 메모리에서 worker에 한 번만 전달되고 저장되지 않는다 (FR-EXT-010)."""
    ctx = request.app.state.ctx
    engine = ctx.service("engine")
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT j.id FROM jobs j JOIN items i ON i.id = j.item_id WHERE j.item_id = :id "
                    "AND i.processing_state = 'NEEDS_PASSWORD' ORDER BY j.created_at DESC LIMIT 1"
                ),
                {"id": item_id},
            )
        ).first()
        if row is None:
            raise ApiError(409, "PASSWORD_NOT_NEEDED", "이 자료는 비밀번호가 필요한 상태가 아닙니다.")
        await conn.execute(
            text(
                "UPDATE jobs SET state = 'queued', current_step = 'extract', finished_at = NULL, "
                "options = jsonb_build_object('needs_secret', true) WHERE id = :j"
            ),
            {"j": row.id},
        )
    ctx.service("job_secrets").put(row.id, body.password)
    ctx.service("job_queue").enqueue(row.id, "extract")
    return {"job_id": str(row.id)}
