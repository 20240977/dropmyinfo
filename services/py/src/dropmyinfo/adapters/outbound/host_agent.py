"""호스트 에이전트 어댑터 (Phase 41, SystemMetricsPort): PC 실측값을 에이전트에서 받는다.

에이전트는 Windows의 127.0.0.1:17833에서만 듣고, api 컨테이너는 host.docker.internal로 부른다.
페어링 토큰은 데이터 루트 config/agent-token(start.ps1이 만든다). 에이전트가 없거나 멈추면 None을 돌려주고
화면은 브라우저가 공개한 정보만 보여 준다(앱의 다른 기능에는 영향 없음).
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

import httpx

DEFAULT_URL = "http://host.docker.internal:17833"
# 실측값은 잠깐 기억해 다시 쓴다. 에이전트가 값을 모으는 데 약 1초 걸리고, 여러 화면이 동시에 상태·기능을 물으면
# 그만큼 화면 전환이 늦어진다(Phase 48). 에이전트가 꺼지면 늦어도 이 시간 안에 화면에 반영된다.
METRICS_TTL_S = 10.0


class HostAgentClient:
    def __init__(self, config_dir: Path, base_url: str | None = None, timeout: float = 4.0) -> None:
        self._token_file = config_dir / "agent-token"
        self._base = (base_url or os.environ.get("DMI_AGENT_URL") or DEFAULT_URL).rstrip("/")
        self._timeout = timeout
        self._cached: tuple[float, tuple[str, dict[str, Any] | None]] | None = None
        self._lock = asyncio.Lock()

    def _token(self) -> str | None:
        try:
            value = self._token_file.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return value or None

    async def metrics(self) -> tuple[str, dict[str, Any] | None]:
        """('ok', 값) · ('no_token', None) · ('down', None) · ('rejected', None). 결과는 METRICS_TTL_S초 동안 다시 쓴다."""
        async with self._lock:  # 동시에 여러 요청이 와도 에이전트는 한 번만 부른다
            if self._cached and time.monotonic() - self._cached[0] < METRICS_TTL_S:
                return self._cached[1]
            result = await self._fetch_metrics()
            self._cached = (time.monotonic(), result)
            return result

    async def _fetch_metrics(self) -> tuple[str, dict[str, Any] | None]:
        token = self._token()
        if not token:
            return "no_token", None
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(f"{self._base}/v1/metrics", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            return "down", None
        if r.status_code in (401, 403):
            return "rejected", None  # 다른 데이터 루트의 토큰으로 떠 있는 에이전트
        if r.status_code != 200:
            return "down", None
        data: dict[str, Any] = r.json()
        return "ok", data

    async def open_original(self, sha256: str, ext: str, name: str) -> tuple[int, dict[str, Any]]:
        """에이전트에 원본 열기를 맡긴다(해시·형식·이름만 보낸다, 경로는 보내지 않는다). (상태 코드, 응답)"""
        token = self._token()
        if not token:
            return 503, {"code": "AGENT_UNAVAILABLE"}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(
                    f"{self._base}/v1/open",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"sha256": sha256, "ext": ext, "name": name[:200]},
                )
        except httpx.HTTPError:
            return 503, {"code": "AGENT_UNAVAILABLE"}
        body: dict[str, Any] = (
            r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        )
        return r.status_code, body
