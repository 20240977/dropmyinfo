"""생성형 AI 포트 (구현설계서 8.x `GenerativeAI`, 12장). 구현은 chatgpt-bridge 내부 API 클라이언트."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol


class AiError(Exception):
    """브리지 계약의 오류 (AI_NOT_CONNECTED, AI_LIMITED, AI_REAUTH_REQUIRED, AI_NO_PLAN_ACCESS, AI_UNAVAILABLE …)."""

    def __init__(self, code: str, message: str, status: int = 503, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable


@dataclass(frozen=True)
class AiStatus:
    status: str  # connected | disconnected | reauth_required | unavailable
    sharing: bool
    account_label: str | None
    model: str | None


class GenerativeAI(Protocol):
    async def status(self) -> AiStatus: ...

    async def connect(self) -> str: ...

    async def disconnect(self) -> None: ...

    async def models(self) -> dict[str, Any]: ...

    async def select_model(self, slug: str) -> str: ...

    async def generate(
        self, instructions: str, input_text: str, json_schema: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...

    def stream(self, instructions: str, input_text: str) -> AsyncIterator[tuple[str, dict[str, Any]]]: ...
