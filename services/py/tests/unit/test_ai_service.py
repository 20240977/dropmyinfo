"""AI 전송 통제 (Phase 27, FR-AI-009·010, NFR-SEC-005)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from dropmyinfo.application.ai_service import AiService, SendPreview
from dropmyinfo.application.ports.ai import AiError, AiStatus

NOW = datetime(2026, 11, 26, tzinfo=UTC)


class FakeAi:
    async def status(self) -> AiStatus:
        return AiStatus("connected", True, "Connection 1", None)


class FakeRepo:
    def __init__(self, sensitive: list[dict[str, str]] | None = None) -> None:
        self.saved: dict[str, Any] = {}
        self.sensitive = sensitive or []
        self.records: list[tuple[Any, ...]] = []

    async def get_settings(self) -> dict[str, Any]:
        return dict(self.saved)

    async def put_settings(self, values: dict[str, Any], now: datetime) -> None:
        self.saved.update(values)

    async def preview(self, item_ids: list[UUID], chunk_ids: list[UUID] | None) -> SendPreview:
        return SendPreview(len(item_ids), 3, 1200, self.sensitive, 0)

    async def record(self, *args: Any) -> None:
        self.records.append(args)

    async def transmissions(self, limit: int) -> list[dict[str, Any]]:
        return []

    async def set_ai_allowed(self, item_id: UUID, allowed: bool, now: datetime) -> bool:
        return True


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def svc(repo: FakeRepo) -> AiService:
    return AiService(FakeAi(), repo, lambda: NOW)  # type: ignore[arg-type]


def test_defaults_background_off_and_confirm_on() -> None:
    repo = FakeRepo()
    assert run(svc(repo).settings()) == {"background_analysis": False, "confirm_each_question": True}
    st = run(svc(repo).status())
    assert st["status"] == "connected" and st["usage_url"].startswith("https://chatgpt.com/")
    run(
        svc(repo).update_settings(
            {"background_analysis": True, "unknown": True, "confirm_each_question": "yes"}
        )
    )
    assert repo.saved == {"background_analysis": True}


def test_no_send_before_consent() -> None:
    s = svc(FakeRepo())
    with pytest.raises(AiError) as e1:
        run(s.authorize_send("background_analysis", [uuid4()], None, confirmed=False))
    assert e1.value.code == "AI_CONSENT_REQUIRED"
    with pytest.raises(AiError) as e2:
        run(s.authorize_send("question", [uuid4()], None, confirmed=False))
    assert e2.value.code == "AI_CONSENT_REQUIRED"
    assert run(s.authorize_send("question", [uuid4()], None, confirmed=True)).chunk_count == 3


def test_sensitive_items_blocked_until_allowed() -> None:
    repo = FakeRepo(sensitive=[{"id": "x", "title": "계좌 메모"}])
    with pytest.raises(AiError) as e:
        run(svc(repo).authorize_send("question", [uuid4()], None, confirmed=True))
    assert e.value.code == "AI_SENSITIVE_BLOCKED" and "계좌 메모" in e.value.message


def test_record_has_counts_not_text() -> None:
    repo = FakeRepo()
    s = svc(repo)
    ids = [uuid4()]
    p = run(s.authorize_send("question", ids, None, confirmed=True))
    run(s.record("question", ids, p, "GPT-6.2-Sol", "ok"))
    purpose, items, chunks, chars, model, outcome, _now = repo.records[0]
    assert (purpose, items, chunks, chars, model, outcome) == ("question", ids, 3, 1200, "GPT-6.2-Sol", "ok")
