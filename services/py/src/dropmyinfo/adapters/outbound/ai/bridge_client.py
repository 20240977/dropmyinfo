"""chatgpt-bridge 내부 API 클라이언트 (계약: docs/contracts/chatgpt-bridge-internal.md)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from dropmyinfo.application.ports.ai import AiError, AiStatus

UNAVAILABLE = "ChatGPT 브리지에 연결할 수 없습니다. 로컬 검색은 계속 사용할 수 있습니다."


class BridgeClient:
    def __init__(self, base_url: str, token: str, timeout_s: float = 120.0) -> None:
        self._url = base_url.rstrip("/")
        self._headers = {"X-DMI-Internal-Token": token}
        self._timeout = timeout_s

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        # 연결은 2초 안에 안 되면 포기한다 (브리지가 멈춰도 화면이 오래 기다리지 않게)
        return httpx.AsyncClient(
            base_url=self._url,
            headers=self._headers,
            timeout=httpx.Timeout(timeout or self._timeout, connect=2.0),
        )

    @staticmethod
    def _raise(r: httpx.Response) -> None:
        if r.status_code < 400:
            return
        try:
            body = r.json()
            raise AiError(str(body["code"]), str(body["message"]), r.status_code, bool(body.get("retryable")))
        except (ValueError, KeyError, TypeError) as exc:
            raise AiError("AI_UNAVAILABLE", UNAVAILABLE, 503, True) from exc

    async def _call(self, method: str, path: str, body: Any = None, timeout: float | None = None) -> Any:
        try:
            async with self._client(timeout) as c:
                r = await c.request(method, path, json=body)
        except httpx.HTTPError as exc:
            raise AiError("AI_UNAVAILABLE", UNAVAILABLE, 503, True) from exc
        self._raise(r)
        return r.json() if r.content else None

    async def status(self) -> AiStatus:
        try:
            b = await self._call("GET", "/internal/status", timeout=3)
        except AiError:
            return AiStatus("unavailable", False, None, None)
        return AiStatus(str(b["status"]), bool(b["sharing"]), b.get("account_label"), b.get("model"))

    async def connect(self) -> str:
        return str((await self._call("POST", "/internal/connect", timeout=30))["authorize_url"])

    async def disconnect(self) -> None:
        await self._call("DELETE", "/internal/connection", timeout=30)

    async def models(self) -> dict[str, Any]:
        result: dict[str, Any] = await self._call("GET", "/internal/models", timeout=30)
        return result

    async def select_model(self, slug: str) -> str:
        return str((await self._call("PUT", "/internal/model", {"slug": slug}, timeout=30))["selected"])

    async def generate(
        self, instructions: str, input_text: str, json_schema: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        result: dict[str, Any] = await self._call(
            "POST",
            "/internal/generate",
            {"instructions": instructions, "input": input_text, "json_schema": json_schema, "model": None},
        )
        return result

    async def stream(self, instructions: str, input_text: str) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """(이벤트 이름, 데이터) — delta·done·error. 열기 전 오류는 AiError."""
        try:
            async with (
                self._client() as c,
                c.stream(
                    "POST",
                    "/internal/stream",
                    json={"instructions": instructions, "input": input_text, "model": None},
                ) as r,
            ):
                if r.status_code >= 400:
                    await r.aread()
                    self._raise(r)
                name = ""
                async for line in r.aiter_lines():
                    if line.startswith("event:"):
                        name = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        yield name, json.loads(line.split(":", 1)[1])
        except httpx.HTTPError as exc:
            raise AiError("AI_UNAVAILABLE", UNAVAILABLE, 503, True) from exc
