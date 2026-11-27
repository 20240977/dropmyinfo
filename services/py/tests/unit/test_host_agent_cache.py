"""Phase 48: 에이전트 실측값은 잠깐 기억해 다시 쓴다(동시 요청이 와도 한 번만 부른다)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from dropmyinfo.adapters.outbound import host_agent
from dropmyinfo.adapters.outbound.host_agent import HostAgentClient


def test_metrics_are_cached_and_fetched_once_for_concurrent_calls(tmp_path: Path, monkeypatch: Any) -> None:
    (tmp_path / "agent-token").write_text("tok", encoding="utf-8")
    client = HostAgentClient(tmp_path, "http://agent.test")
    calls = {"n": 0}

    async def fake() -> tuple[str, dict[str, Any] | None]:
        calls["n"] += 1
        await asyncio.sleep(0.05)
        return "ok", {"cpu_percent": 12.5}

    monkeypatch.setattr(client, "_fetch_metrics", fake)

    async def go() -> list[Any]:
        return list(await asyncio.gather(*[client.metrics() for _ in range(5)]))

    results = asyncio.run(go())
    assert calls["n"] == 1 and all(r == ("ok", {"cpu_percent": 12.5}) for r in results)
    monkeypatch.setattr(host_agent, "METRICS_TTL_S", 0.0)
    asyncio.run(client.metrics())
    assert calls["n"] == 2
