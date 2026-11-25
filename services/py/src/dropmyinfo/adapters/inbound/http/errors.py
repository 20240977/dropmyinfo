"""API 오류 형식 (구현설계서 15.1, 15.4): {code, user_message, retryable, details_ref}."""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = structlog.get_logger()


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, user_message: str, retryable: bool = False, **extra: Any
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.user_message = user_message
        self.retryable = retryable
        self.extra = extra


def error_body(request: Request, code: str, message: str, retryable: bool, **extra: Any) -> dict[str, Any]:
    return {
        "code": code,
        "user_message": message,
        "retryable": retryable,
        "details_ref": getattr(request.state, "request_id", None),
        **extra,
    }


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            error_body(request, exc.code, exc.user_message, exc.retryable, **exc.extra),
            status_code=exc.status,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [".".join(str(p) for p in e.get("loc", ())) for e in exc.errors()]
        return JSONResponse(
            error_body(request, "INVALID_REQUEST", "요청 형식이 올바르지 않습니다.", False, fields=fields),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        message = "찾을 수 없습니다." if exc.status_code == 404 else "요청을 처리할 수 없습니다."
        return JSONResponse(error_body(request, code, message, False), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.error("unhandled_error", error_type=type(exc).__name__, path=request.url.path)
        return JSONResponse(
            error_body(
                request, "INTERNAL_ERROR", "처리 중 문제가 생겼습니다. 잠시 후 다시 시도하세요.", True
            ),
            status_code=500,
        )
