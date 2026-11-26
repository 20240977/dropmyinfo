"""검색 결합(RRF)·자료 집계·스니펫 (Phase 21, 구현설계서 11.4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dropmyinfo.domain.ranking import ItemMeta, aggregate, highlight_terms, recency_boost, rrf, snippet

NOW = datetime(2026, 11, 26, tzinfo=UTC)


def meta(title: str, filename: str = "x.txt", tags: str = "", age_days: int = 365) -> ItemMeta:
    return ItemMeta(title, filename, tags, NOW - timedelta(days=age_days))


def test_rrf_sums_paths_and_ignores_duplicates_within_a_path() -> None:
    s = rrf({"K": ["a", "b", "a"], "V": ["b", "c"]})
    assert s["b"] == 1 / 62 + 1 / 61
    assert s["a"] == 1 / 61
    assert s["c"] == 1 / 62
    assert max(s, key=lambda k: s[k]) == "b"  # 두 경로에서 모두 나온 청크가 1위


def test_aggregate_best_plus_second_and_max_three_chunks() -> None:
    scores = {"c1": 0.03, "c2": 0.02, "c3": 0.01, "c4": 0.005, "d1": 0.031}
    owner = {"c1": "A", "c2": "A", "c3": "A", "c4": "A", "d1": "B"}
    out = aggregate(scores, owner, [], {"A": meta("가"), "B": meta("나")}, "검색어", NOW)
    assert [o.item_id for o in out] == ["A", "B"]  # 0.03 + 0.3×0.02 > 0.031
    assert out[0].chunk_ids == ["c1", "c2", "c3"]


def test_metadata_only_items_and_title_filename_boosts() -> None:
    out = aggregate(
        {},
        {},
        ["B", "A"],
        {"A": meta("네트워크 프로그래밍", "과제.txt"), "B": meta("다른 자료", "네트워크프로그래밍_정리.md")},
        "네트워크프로그래밍",
        NOW,
    )
    by = {o.item_id: o for o in out}
    assert "title_exact" in by["A"].reasons
    assert "filename" in by["B"].reasons
    assert out[0].item_id == "A"  # 제목 완전 일치 보정(0.02)이 파일명(0.015)·M 순위 차이보다 크다


def test_recency_boost_is_small_and_decays() -> None:
    assert recency_boost(NOW, NOW) == 0.003
    assert recency_boost(NOW - timedelta(days=30), NOW) == 0.0015
    assert recency_boost(NOW - timedelta(days=3650), NOW) < 1e-6


def test_snippet_window_and_ellipsis() -> None:
    text = "가" * 300 + "소켓 서버" + "나" * 300
    s = snippet(text, ["소켓"])
    assert s.startswith("…") and s.endswith("…")
    assert "소켓 서버" in s
    assert len(s) <= 110 * 2 + len("소켓") + 2
    assert snippet("짧은 본문", ["없음"]) == "짧은 본문"


def test_highlight_terms() -> None:
    assert highlight_terms("네트워크 프로그래밍 a") == ["네트워크", "프로그래밍", "네트워크프로그래밍"]
    assert highlight_terms("TCP") == ["tcp"]
