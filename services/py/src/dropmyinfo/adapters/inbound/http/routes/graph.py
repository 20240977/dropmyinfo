"""지식 탐험 그래프 API (구현설계서 14.1, FR-VIZ-006·009)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query, Request

from dropmyinfo.domain.graph import clamp_per_cluster

router = APIRouter(prefix="/api/v1")

Cluster = Literal["all", "documents", "sheets", "images", "notes", "other"]


@router.get("/graph")
async def graph(
    request: Request,
    cluster: Cluster = "all",
    limit_per_cluster: int | None = Query(default=None, ge=1, le=1000),
) -> dict[str, Any]:
    """루트·형식 군집·군집별 최근 자료 노드(최대 30개 기본)와 보이지 않는 자료 수."""
    q = request.app.state.ctx.service("graph_queries")
    result: dict[str, Any] = await q.graph(cluster, clamp_per_cluster(limit_per_cluster))
    return result
