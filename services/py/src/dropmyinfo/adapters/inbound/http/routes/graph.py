"""지식 탐험 그래프 API (구현설계서 14.1·14.4, FR-VIZ-006·009, FR-SRC-012)."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from dropmyinfo.domain.graph import clamp_per_cluster

router = APIRouter(prefix="/api/v1")

Cluster = Literal["all", "documents", "sheets", "images", "notes", "other"]


@router.get("/graph")
async def graph(
    request: Request,
    cluster: Cluster = "all",
    limit_per_cluster: int | None = Query(default=None, ge=1, le=1000),
    view: Literal["format", "topic"] = "format",
    focus: str = Query(default="", max_length=40 * 50),
) -> dict[str, Any]:
    """루트·형식 군집·군집별 최근 자료 노드(기본 30개)와 보이지 않는 자료 수.

    view=topic이면 주제 군집(topics)을 더한다. focus(쉼표로 구분한 자료 id, 최대 50개)는 상한과 관계없이 노드에 넣는다
    (검색 결과를 관계도로 열 때). links는 화면에 있는 자료끼리의 '비슷한 자료' 연결이다.
    """
    ids: list[str] = []
    for part in focus.split(",")[:50]:
        try:
            ids.append(str(UUID(part.strip())))
        except ValueError:
            continue
    q = request.app.state.ctx.service("graph_queries")
    result: dict[str, Any] = await q.graph(cluster, clamp_per_cluster(limit_per_cluster), view, ids)
    return result


@router.get("/items/{item_id}/relations")
async def item_relations(request: Request, item_id: UUID) -> dict[str, Any]:
    """자료 하나의 연결과 연결 이유: 주제(AI 추정·내가 확정), 언급한 개체, 비슷한 자료."""
    rels = await request.app.state.ctx.service("graph_queries").item_relations(item_id)
    return {"item_id": str(item_id), "relations": rels}
