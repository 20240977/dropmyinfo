"""로컬 API 보호 미들웨어 (구현설계서 D-IMP-20, 15.1).

- Host 헤더 허용 목록: DNS 리바인딩 방지
- 변경 요청의 Origin 검사 + CSRF 이중 제출 토큰(쿠키 dmi_csrf == 헤더 X-DMI-CSRF)
- 요청 ID 부여, 게이트 모드에서 허용 경로 외 503
"""

from __future__ import annotations

import hmac
import secrets
import time
import uuid
from typing import Any

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from dropmyinfo.adapters.inbound.http.context import AppContext
from dropmyinfo.adapters.inbound.http.errors import error_body
from dropmyinfo.domain.gate import GateState

log = structlog.get_logger()

CSRF_COOKIE = "dmi_csrf"
CSRF_HEADER = "x-dmi-csrf"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
HOST_EXEMPT = frozenset({"/api/v1/system/health"})  # 컨테이너 헬스체크(127.0.0.1:8000)
GATE_ALLOWED = frozenset(
    {"/api/v1/system/health", "/api/v1/system/gate", "/api/v1/system/gate/confirm", "/api/v1/session"}
)


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


# 백업 중에도 허용하는 쓰기: 세션·시스템·백업 자체·내부 API
MAINTENANCE_EXEMPT = ("/api/v1/session", "/api/v1/system/", "/api/v1/backups", "/api/v1/internal/")


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, ctx: AppContext) -> None:
        super().__init__(app)
        self.ctx = ctx
        self._redis: Any = None
        self._pause_checked = -10.0
        self._pause_value = False

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = "req_" + uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        path = request.url.path
        try:
            denied = self._check(request, path)
            if denied is not None:
                return denied
            if (
                request.method in UNSAFE_METHODS
                and not path.startswith(MAINTENANCE_EXEMPT)
                and await self._paused()
            ):
                body = error_body(
                    request, "MAINTENANCE_BACKUP", "백업 중입니다. 잠시 뒤 자동으로 다시 시도합니다.", True
                )
                return JSONResponse(body, status_code=503, headers={"Retry-After": "5"})
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            response.headers.setdefault("Cache-Control", "no-store")
            return response
        finally:
            log.info(
                "request",
                method=request.method,
                path=path,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            structlog.contextvars.unbind_contextvars("request_id")

    async def _paused(self) -> bool:
        """백업 중 쓰기 대기 (구현설계서 18.2): Redis 키 dmi:maintenance. 1초 동안 결과를 기억한다."""
        now = time.monotonic()
        if now - self._pause_checked < 1.0:
            return self._pause_value
        self._pause_checked = now
        try:
            import redis.asyncio as aioredis

            if self._redis is None:
                self._redis = aioredis.from_url(self.ctx.service("redis_url"), socket_timeout=0.5)
            self._pause_value = bool(await self._redis.exists("dmi:maintenance"))
        except Exception:
            self._pause_value = False
        return self._pause_value

    def _deny(self, request: Request, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(error_body(request, code, message, False), status_code=status)

    def _check(self, request: Request, path: str) -> JSONResponse | None:
        host = request.headers.get("host", "")
        exempt = path in HOST_EXEMPT or path.startswith("/api/v1/internal/")
        if not exempt and host not in self.ctx.allowed_hosts:
            return self._deny(request, 421, "HOST_NOT_ALLOWED", "허용되지 않은 주소로 접근했습니다.")

        if request.method in UNSAFE_METHODS:
            origin = request.headers.get("origin")
            if origin not in self.ctx.allowed_origins:
                return self._deny(
                    request, 403, "ORIGIN_NOT_ALLOWED", "다른 사이트에서 보낸 요청은 처리하지 않습니다."
                )
            cookie = request.cookies.get(CSRF_COOKIE, "")
            header = request.headers.get(CSRF_HEADER, "")
            if not cookie or not header or not hmac.compare_digest(cookie, header):
                return self._deny(
                    request, 403, "CSRF_INVALID", "보안 토큰이 없거나 맞지 않습니다. 페이지를 새로 고치세요."
                )

        snap = self.ctx.gate_snapshot
        gate_open = (snap is not None and snap.decision.state is GateState.READY) or exempt
        if path.startswith("/api/") and path not in GATE_ALLOWED and not gate_open:
            return self._deny(request, 503, "SYSTEM_GATE_BLOCKED", "저장 위치 확인이 필요합니다.")
        return None
