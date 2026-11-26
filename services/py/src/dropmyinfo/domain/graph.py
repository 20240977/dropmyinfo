"""지식 탐험 그래프 (Phase 31, 구현설계서 14.1, FR-VIZ-006·009, PRD UI-11.4).

루트(`실제 자료`, 전체 수) → 형식 군집 5종(프로토타입 색) → 군집마다 최근 수정 순 자료 노드 최대 N개.
노드는 모두 실제 자료다(가상 노드 0). 보이지 않는 자료 수는 hidden_node_count로 알린다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from dropmyinfo.domain.item import CLUSTER_COLORS, CLUSTER_TITLES, FormatCluster

DEFAULT_PER_CLUSTER = 30
MAX_PER_CLUSTER = 100
CLUSTER_ORDER = [c.value for c in FormatCluster]  # documents, sheets, images, notes, other


@dataclass(frozen=True)
class GraphNode:
    id: str
    cluster: str
    title: str
    ext: str
    relative_path: str
    kind_label: str
    size_bytes: int
    modified_at: str | None


def clamp_per_cluster(value: int | None) -> int:
    if value is None:
        return DEFAULT_PER_CLUSTER
    return max(1, min(MAX_PER_CLUSTER, value))


def build_graph(counts: dict[str, int], nodes: list[GraphNode], cluster: str = "all") -> dict[str, Any]:
    """counts: 군집별 전체 자료 수(삭제 제외). nodes: 군집별 최근 순으로 이미 잘라 둔 노드."""
    wanted = CLUSTER_ORDER if cluster == "all" else [c for c in CLUSTER_ORDER if c == cluster]
    by_cluster: dict[str, list[GraphNode]] = {c: [] for c in CLUSTER_ORDER}
    for n in nodes:
        by_cluster.setdefault(n.cluster, []).append(n)
    clusters: list[dict[str, Any]] = []
    hidden = 0
    for key in wanted:
        count = counts.get(key, 0)
        if count == 0:
            continue
        shown = by_cluster.get(key, [])
        hidden += count - len(shown)
        fc = FormatCluster(key)
        clusters.append(
            {
                "key": key,
                "title": CLUSTER_TITLES[fc],
                "color": CLUSTER_COLORS[fc],
                "count": count,
                "hidden_node_count": count - len(shown),
                "nodes": [
                    {
                        "id": n.id,
                        "title": n.title,
                        "ext": n.ext,
                        "relative_path": n.relative_path,
                        "kind_label": n.kind_label,
                        "size_bytes": n.size_bytes,
                        "modified_at": n.modified_at,
                    }
                    for n in shown
                ],
            }
        )
    total = sum(counts.values())
    return {
        "root": {"label": "실제 자료", "count": total},
        "clusters": clusters,
        "node_count": sum(len(c["nodes"]) for c in clusters),
        "hidden_node_count": hidden,
        "total": total,
    }


# 주제 군집 색: 형식 군집 5색과 겹치지 않는 팔레트를 차례로 쓴다
TOPIC_COLORS = ("#e5484d", "#0ea5e9", "#d9a400", "#14b8a6", "#ec4899", "#7cb518", "#f97316", "#8b5cf6")


def topic_color(index: int) -> str:
    return TOPIC_COLORS[index % len(TOPIC_COLORS)]
