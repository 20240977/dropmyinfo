"""Phase 46: 로컬 사용 이벤트에 원문·검색어·파일 이름이 들어가지 않는다 (PRD UI-12)."""

from __future__ import annotations

import pytest

from dropmyinfo.domain.usage import ALLOWED, CLIENT_EVENTS, UsageRejected, sanitize


def test_keeps_only_allowed_props_and_enum_like_values() -> None:
    out = sanitize(
        "search_submitted",
        {
            "mode": "hybrid",
            "result_count": 12,
            "latency_ms": 183.47,
            "query_chars": 9,
            "query": "우리 회사 3분기 매출",  # 허용 목록 밖 → 버림
            "filtered": True,
        },
    )
    assert out == {
        "mode": "hybrid",
        "result_count": 12,
        "latency_ms": 183.5,
        "query_chars": 9,
        "filtered": True,
    }


@pytest.mark.parametrize(
    "value",
    [
        "우리 회사 매출",
        "a b",
        "x" * 33,
        r"C:\Users\me\비밀.pdf",
        "https://example.com/?token=abc",
        "line\nbreak",
    ],
)
def test_free_text_values_are_dropped(value: str) -> None:
    assert sanitize("ingest_failed", {"ext": value, "step": "extract", "code": "OCR_FAILED"}) == {
        "step": "extract",
        "code": "OCR_FAILED",
    }


def test_unknown_event_rejected_and_numbers_bounded() -> None:
    with pytest.raises(UsageRejected):
        sanitize("query_text_logged", {})
    assert sanitize("export_completed", {"items": float("nan"), "bytes": 10**13}) == {}


def test_no_event_allows_sensitive_prop_names() -> None:
    forbidden = {
        "query",
        "q",
        "text",
        "body",
        "content",
        "question",
        "answer",
        "note",
        "title",
        "filename",
        "path",
        "url",
    }
    for name, props in ALLOWED.items():
        assert not (props & forbidden), name
    assert set(ALLOWED) >= CLIENT_EVENTS
