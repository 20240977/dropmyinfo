"""컨테이너 내부 전용 API. Nginx가 외부에서 /api/v1/internal/ 경로를 막고, 공유 토큰으로 한 번 더 확인한다."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Request

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.adapters.inbound.http.secrets import token_ok

router = APIRouter(prefix="/api/v1/internal")


@router.get("/job-secret/{job_id}")
async def take_job_secret(request: Request, job_id: UUID) -> dict[str, str | None]:
    ctx = request.app.state.ctx
    if not token_ok(ctx.service("internal_token"), request.headers.get("x-dmi-internal")):
        raise ApiError(404, "NOT_FOUND", "찾을 수 없습니다.")
    return {"password": ctx.service("job_secrets").take(job_id)}
