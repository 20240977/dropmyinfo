"""지식 탐험 그래프 (Phase 31): 실제 자료만, 군집당 상한, 보이지 않는 수, 빈 군집 제외."""

from __future__ import annotations

from dropmyinfo.domain.graph import GraphNode, build_graph, clamp_per_cluster


def node(i: int, cluster: str) -> GraphNode:
    return GraphNode(f"id{i}", cluster, f"자료{i}", "PDF", f"a/{i}.pdf", "실제 로컬 파일", 10, None)


def test_graph_counts_hidden_nodes_and_skips_empty_clusters() -> None:
    counts = {"documents": 45, "images": 2, "sheets": 0}
    nodes = [node(i, "documents") for i in range(30)] + [node(100 + i, "images") for i in range(2)]
    g = build_graph(counts, nodes)
    assert g["root"] == {"label": "실제 자료", "count": 47}
    assert [c["key"] for c in g["clusters"]] == ["documents", "images"]  # 프로토타입 순서, 빈 군집 제외
    docs = g["clusters"][0]
    assert docs["title"] == "문서" and docs["color"] == "#6f86ff"
    assert docs["count"] == 45 and len(docs["nodes"]) == 30 and docs["hidden_node_count"] == 15
    assert g["node_count"] == 32 and g["hidden_node_count"] == 15 and g["total"] == 47


def test_graph_single_cluster_and_limits() -> None:
    g = build_graph({"documents": 3, "notes": 1}, [node(1, "notes")], cluster="notes")
    assert [c["key"] for c in g["clusters"]] == ["notes"] and g["total"] == 4
    assert clamp_per_cluster(None) == 30 and clamp_per_cluster(0) == 1 and clamp_per_cluster(999) == 100


def test_graph_nodes_are_only_real_items() -> None:
    g = build_graph({}, [])
    assert g["clusters"] == [] and g["node_count"] == 0 and g["root"]["count"] == 0
