"""자료 관계 생성 정책 (Phase 33, 구현설계서 14.4, D-IMP-18).

- HAS_TOPIC: 자료 → 주제. 주제는 태그에서 온다. AI 태그는 provenance 'ai'(AI 추정), 사용자 태그는 'user'(내가 확정).
  같은 주제를 둘 다 붙였으면 사용자 쪽 하나로 합친다.
- MENTIONS: 자료 → 개체(사람·기관·과목·프로젝트 등, AI 분석 entities). 날짜·할 일 같은 일회성 개체는 관계로 만들지 않는다.
- SIMILAR_TO: 자료 ↔ 자료. 본문 의미 유사도 상위 N개(기본 5), 하한 이상만. 방향 없는 관계라 (작은 id, 큰 id)로 한 번만 둔다.
- 주제·개체 노드 id는 정규화한 이름에서 결정적으로 만든다(같은 이름 = 같은 노드 = 연결 병합).
- 신뢰도(weight)가 낮은 관계는 저장하되 화면에서 숨긴다(SHOW_MIN).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from uuid import UUID, uuid5

NS = UUID("6a1c3f0e-8d7b-4e2a-9c51-3b0f6d2e7a90")
SIMILAR_STORE_MIN = 0.85  # 저장 하한
SIMILAR_SHOW_MIN = 0.88  # 화면 표시 하한 (e5-base는 무관한 글도 0.80 안팎)
SIMILAR_TOP_N = 5
AI_TOPIC_WEIGHT = 0.7
USER_TOPIC_WEIGHT = 1.0
MENTION_TYPES = frozenset({"person", "org", "place", "project", "course"})
ENTITY_LABEL = {"person": "사람", "org": "기관", "place": "장소", "project": "프로젝트", "course": "과목"}


@dataclass(frozen=True)
class Relation:
    source_id: UUID
    target_id: UUID
    type: str  # HAS_TOPIC | MENTIONS | SIMILAR_TO
    weight: float
    reason: str
    provenance: str  # ai | user | system


def normalize_name(name: str) -> str:
    s = unicodedata.normalize("NFKC", name).strip().lower()
    return re.sub(r"\s+", " ", s)


def topic_id(name: str) -> UUID:
    return uuid5(NS, "topic:" + normalize_name(name))


def entity_id(kind: str, name: str) -> UUID:
    return uuid5(NS, f"entity:{kind}:{normalize_name(name)}")


def topic_relations(item_id: UUID, ai_tags: list[str], user_tags: list[str]) -> list[Relation]:
    out: dict[UUID, Relation] = {}
    for name in ai_tags:
        if normalize_name(name):
            out[topic_id(name)] = Relation(
                item_id,
                topic_id(name),
                "HAS_TOPIC",
                AI_TOPIC_WEIGHT,
                f"AI가 추정한 주제 '{name.strip()}'",
                "ai",
            )
    for name in user_tags:  # 사용자 확정이 AI 추정을 덮는다
        if normalize_name(name):
            out[topic_id(name)] = Relation(
                item_id,
                topic_id(name),
                "HAS_TOPIC",
                USER_TOPIC_WEIGHT,
                f"내가 붙인 태그 '{name.strip()}'",
                "user",
            )
    return list(out.values())


def mention_relations(item_id: UUID, entities: list[dict[str, object]]) -> list[Relation]:
    out: dict[UUID, Relation] = {}
    for e in entities:
        kind, name = str(e.get("type", "")), str(e.get("text", "")).strip()
        if kind not in MENTION_TYPES or not normalize_name(name) or len(name) > 60:
            continue
        eid = entity_id(kind, name)
        out[eid] = Relation(item_id, eid, "MENTIONS", 0.8, f"{ENTITY_LABEL[kind]} '{name}'을(를) 언급", "ai")
    return list(out.values())


def similar_relations(item_id: UUID, neighbors: list[tuple[UUID, float]]) -> list[Relation]:
    """neighbors: (다른 자료 id, 유사도). 자기 자신·하한 미만 제외, 상위 N개, (작은 id, 큰 id) 순서."""
    best: dict[UUID, float] = {}
    for other, sim in neighbors:
        if other == item_id or sim < SIMILAR_STORE_MIN:
            continue
        best[other] = max(sim, best.get(other, 0.0))
    top = sorted(best.items(), key=lambda kv: -kv[1])[:SIMILAR_TOP_N]
    out = []
    for other, sim in top:
        a, b = sorted((item_id, other), key=str)
        out.append(
            Relation(a, b, "SIMILAR_TO", round(sim, 4), f"본문 내용이 비슷함 (유사도 {sim:.2f})", "system")
        )
    return out


def merge(relations: list[Relation]) -> list[Relation]:
    """(출발, 도착, 종류)가 같은 관계는 하나로: 사용자 > AI > 시스템, 같으면 weight가 큰 쪽."""
    rank = {"user": 2, "ai": 1, "system": 0}
    out: dict[tuple[UUID, UUID, str], Relation] = {}
    for r in relations:
        key = (r.source_id, r.target_id, r.type)
        cur = out.get(key)
        if cur is None or (rank[r.provenance], r.weight) > (rank[cur.provenance], cur.weight):
            out[key] = r
    return list(out.values())


def is_visible(r: Relation) -> bool:
    return r.type != "SIMILAR_TO" or r.weight >= SIMILAR_SHOW_MIN
