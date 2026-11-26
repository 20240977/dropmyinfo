"""worker용 동기 브리지 클라이언트 (generate만)."""

from __future__ import annotations

from typing import Any

import httpx

from dropmyinfo.application.ports.ai import AiError

UNAVAILABLE = "ChatGPT 브리지에 연결할 수 없습니다."


class BridgeSyncClient:
    def __init__(self, base_url: str, token: str, timeout_s: float = 180.0) -> None:
        self._url = base_url.rstrip("/")
        self._headers = {"X-DMI-Internal-Token": token}
        self._timeout = httpx.Timeout(timeout_s, connect=3.0)

    def generate(
        self, instructions: str, input_text: str, json_schema: dict[str, Any] | None
    ) -> dict[str, Any]:
        try:
            r = httpx.post(
                f"{self._url}/internal/generate",
                headers=self._headers,
                json={
                    "instructions": instructions,
                    "input": input_text,
                    "json_schema": json_schema,
                    "model": None,
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise AiError("AI_UNAVAILABLE", UNAVAILABLE, 503, True) from exc
        if r.status_code >= 400:
            try:
                b = r.json()
                raise AiError(str(b["code"]), str(b["message"]), r.status_code, bool(b.get("retryable")))
            except (ValueError, KeyError, TypeError) as exc:
                raise AiError("AI_UNAVAILABLE", UNAVAILABLE, 503, True) from exc
        result: dict[str, Any] = r.json()
        return result
