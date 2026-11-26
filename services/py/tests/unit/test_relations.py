"""관계 생성 정책 (Phase 33): AI 추정·사용자 확정 구분, 낮은 신뢰도 숨김, 중복 연결 병합."""

from __future__ import annotations

from uuid import UUID, uuid4

from dropmyinfo.domain.relations import (
    SIMILAR_SHOW_MIN,
    SIMILAR_TOP_N,
    Relation,
    entity_id,
    is_visible,
    merge,
    mention_relations,
    similar_relations,
    topic_id,
    topic_relations,
)


def test_topic_ids_are_stable_and_user_overrides_ai() -> None:
    assert topic_id("소켓 서버") == topic_id("  소켓   서버 ") == topic_id("소켓 서버".upper())
    item = uuid4()
    rels = topic_relations(item, ["소켓 서버", "기말 과제"], ["기말  과제", "내 태그"])
    by_target = {r.target_id: r for r in rels}
    assert len(rels) == 3  # 같은 주제는 하나로
    assert by_target[topic_id("기말 과제")].provenance == "user"  # 사용자 확정이 AI 추정을 덮는다
    assert by_target[topic_id("소켓 서버")].provenance == "ai"
    assert all(r.type == "HAS_TOPIC" and r.source_id == item for r in rels)


def test_mentions_skip_dates_and_tasks() -> None:
    item = uuid4()
    rels = mention_relations(
        item,
        [
            {"type": "person", "text": "김민수 교수님"},
            {"type": "course", "text": "네트워크프로그래밍"},
            {"type": "date", "text": "12월 3일"},
            {"type": "task", "text": "소켓 서버를 구현해 제출"},
            {"type": "person", "text": "김민수 교수님"},
        ],
    )
    assert {r.target_id for r in rels} == {
        entity_id("person", "김민수 교수님"),
        entity_id("course", "네트워크프로그래밍"),
    }
    assert entity_id("person", "x") != topic_id("x")


def test_similar_top_n_threshold_and_canonical_order() -> None:
    me = UUID("ffffffff-0000-4000-8000-000000000000")
    others = [(uuid4(), 0.95 - i * 0.01) for i in range(8)] + [(me, 1.0), (uuid4(), 0.80)]
    rels = similar_relations(me, others)
    assert len(rels) == SIMILAR_TOP_N  # 자기 자신·하한 미만 제외, 상위 5개
    assert all(str(r.source_id) < str(r.target_id) for r in rels)  # 방향 없는 관계는 한 번만
    assert rels[0].weight == 0.95 and "유사도 0.95" in rels[0].reason


def test_low_confidence_hidden_and_merge_prefers_user() -> None:
    a, b = uuid4(), uuid4()
    low = Relation(a, b, "SIMILAR_TO", SIMILAR_SHOW_MIN - 0.01, "", "system")
    assert not is_visible(low) and is_visible(Relation(a, b, "SIMILAR_TO", SIMILAR_SHOW_MIN, "", "system"))
    t = topic_id("주제")
    merged = merge(
        [Relation(a, t, "HAS_TOPIC", 0.7, "ai", "ai"), Relation(a, t, "HAS_TOPIC", 1.0, "user", "user")]
    )
    assert len(merged) == 1 and merged[0].provenance == "user"
