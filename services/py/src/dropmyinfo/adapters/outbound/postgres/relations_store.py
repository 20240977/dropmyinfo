"""자료 관계 저장·조회 (Phase 33, 구현설계서 14.4).

rebuild_item_relations는 동기 Connection으로 동작한다. worker(동기 엔진)는 그대로 부르고,
api(비동기 엔진)는 AsyncConnection.run_sync로 부른다. 같은 트랜잭션 안에서 지우고 다시 넣는다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from dropmyinfo.domain.relations import (
    SIMILAR_SHOW_MIN,
    Relation,
    entity_id,
    mention_relations,
    merge,
    similar_relations,
    topic_id,
    topic_relations,
)

EF_SEARCH = 100


def _neighbors(conn: Connection, item_id: UUID) -> list[tuple[UUID, float]]:
    """자료의 첫 본문 조각 벡터로 HNSW 이웃 40개를 찾아 자료별 최고 유사도를 돌려준다."""
    conn.execute(text(f"SET LOCAL hnsw.ef_search = {EF_SEARCH}"))
    conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    rows = conn.execute(
        text(
            "WITH me AS ("
            "  SELECT e.embedding, e.model_version FROM chunk_embeddings e JOIN chunks c ON c.id = e.chunk_id "
            "  WHERE c.item_id = :i AND c.is_current ORDER BY c.ordinal LIMIT 1) "
            "SELECT c2.item_id, max(1 - n.d) AS sim FROM me, LATERAL ("
            "  SELECT e2.chunk_id, e2.embedding <=> me.embedding AS d FROM chunk_embeddings e2 "
            "  WHERE e2.model_version = me.model_version ORDER BY e2.embedding <=> me.embedding LIMIT 40) n "
            "JOIN chunks c2 ON c2.id = n.chunk_id AND c2.is_current "
            "JOIN items i2 ON i2.id = c2.item_id AND i2.deleted_at IS NULL "
            "WHERE c2.item_id <> :i GROUP BY c2.item_id"
        ),
        {"i": item_id},
    )
    return [(r.item_id, float(r.sim)) for r in rows]


def rebuild_item_relations(conn: Connection, item_id: UUID, now: datetime) -> int:
    """자료 하나의 관계(주제·개체·비슷한 자료)를 다시 만든다. 만든 관계 수를 돌려준다."""
    tags = conn.execute(
        text(
            "SELECT t.name, it.origin FROM item_tags it JOIN tags t ON t.id = it.tag_id WHERE it.item_id = :i"
        ),
        {"i": item_id},
    ).all()
    ai_tags = [r.name for r in tags if r.origin == "ai"]
    user_tags = [r.name for r in tags if r.origin == "user"]
    ent_row = conn.execute(
        text(
            "SELECT a.result FROM analyses a JOIN items i ON i.id = a.item_id AND a.version_id = i.current_version_id "
            "WHERE a.item_id = :i AND a.kind = 'entities' ORDER BY a.created_at DESC LIMIT 1"
        ),
        {"i": item_id},
    ).first()
    entities: list[dict[str, Any]] = list((ent_row.result or {}).get("entities", [])) if ent_row else []
    rels: list[Relation] = merge(
        topic_relations(item_id, ai_tags, user_tags)
        + mention_relations(item_id, entities)
        + similar_relations(item_id, _neighbors(conn, item_id))
    )
    names: dict[UUID, tuple[str, str]] = {}
    for n in ai_tags + user_tags:
        names[topic_id(n)] = ("topic", n.strip())
    for e in entities:
        kind, name = str(e.get("type", "")), str(e.get("text", "")).strip()
        names.setdefault(entity_id(kind, name), (kind, name))
    conn.execute(
        text("DELETE FROM relations WHERE source_id = :i AND type IN ('HAS_TOPIC','MENTIONS')"),
        {"i": item_id},
    )
    conn.execute(
        text("DELETE FROM relations WHERE type = 'SIMILAR_TO' AND (source_id = :i OR target_id = :i)"),
        {"i": item_id},
    )
    for r in rels:
        if r.type != "SIMILAR_TO" and r.target_id in names:
            kind, name = names[r.target_id]
            conn.execute(
                text(
                    "INSERT INTO graph_entities (id, kind, name, created_at) VALUES (:id, :k, :n, :now) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {"id": r.target_id, "k": kind, "n": name, "now": now},
            )
        conn.execute(
            text(
                "INSERT INTO relations (source_id, target_id, type, weight, reason, provenance, created_at) "
                "VALUES (:s, :t, :ty, :w, :r, :p, :now) ON CONFLICT (source_id, target_id, type) DO UPDATE "
                "SET weight = EXCLUDED.weight, reason = EXCLUDED.reason, provenance = EXCLUDED.provenance"
            ),
            {
                "s": r.source_id,
                "t": r.target_id,
                "ty": r.type,
                "w": r.weight,
                "r": r.reason,
                "p": r.provenance,
                "now": now,
            },
        )
    return len(rels)


def item_relations(conn: Connection, item_id: UUID) -> list[dict[str, Any]]:
    """자료 하나의 보이는 관계와 연결 이유 (낮은 신뢰도 SIMILAR_TO는 숨김)."""
    rows = conn.execute(
        text(
            "SELECT r.type, r.weight, r.reason, r.provenance, "
            "  CASE WHEN r.source_id = :i THEN r.target_id ELSE r.source_id END AS other, "
            "  g.kind AS g_kind, g.name AS g_name, i.display_title AS i_title, i.ext AS i_ext "
            "FROM relations r "
            "LEFT JOIN graph_entities g ON g.id = r.target_id AND r.type <> 'SIMILAR_TO' "
            "LEFT JOIN items i ON i.id = CASE WHEN r.source_id = :i THEN r.target_id ELSE r.source_id END "
            "  AND r.type = 'SIMILAR_TO' AND i.deleted_at IS NULL "
            "WHERE (r.source_id = :i OR (r.target_id = :i AND r.type = 'SIMILAR_TO')) "
            "  AND (r.type <> 'SIMILAR_TO' OR (r.weight >= :min AND i.id IS NOT NULL)) "
            "ORDER BY CASE r.type WHEN 'HAS_TOPIC' THEN 0 WHEN 'MENTIONS' THEN 1 ELSE 2 END, r.weight DESC"
        ),
        {"i": item_id, "min": SIMILAR_SHOW_MIN},
    )
    out = []
    for r in rows:
        if r.type == "SIMILAR_TO":
            other = {"id": str(r.other), "kind": "item", "title": r.i_title, "ext": r.i_ext}
        else:
            other = {"id": str(r.other), "kind": r.g_kind or "topic", "title": r.g_name or ""}
        out.append(
            {
                "type": r.type,
                "weight": float(r.weight),
                "reason": r.reason,
                "provenance": r.provenance,
                "confirmed": r.provenance == "user",
                "other": other,
            }
        )
    return out
