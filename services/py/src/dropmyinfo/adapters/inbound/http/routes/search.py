"""검색 API (구현설계서 15.2·11장, FR-SRC-001~008)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.adapters.outbound.postgres.search_engine import SearchFilters

router = APIRouter(prefix="/api/v1")


def _csv(v: str | None) -> tuple[str, ...]:
    return tuple(x.strip() for x in (v or "").split(",") if x.strip())


def _date(v: str | None, name: str) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v)
    except ValueError as exc:
        raise ApiError(422, "INVALID_FILTER", f"{name} 날짜 형식이 올바르지 않습니다.") from exc


@router.get("/search")
async def search(
    request: Request,
    q: str = "",
    cluster: str | None = None,
    ext: str | None = None,
    kind: str | None = None,
    saved_from: str | None = None,
    saved_to: str | None = None,
    source_id: UUID | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """결과는 자료 단위. 점수는 X-DMI-Debug: 1 헤더가 있을 때만 응답에 넣는다 (PRD UI-4.3)."""
    filters = SearchFilters(
        clusters=_csv(cluster),
        exts=_csv(ext),
        kinds=_csv(kind),
        saved_from=_date(saved_from, "saved_from"),
        saved_to=_date(saved_to, "saved_to"),
        source_id=source_id,
    )
    debug = request.headers.get("x-dmi-debug") == "1"
    engine = request.app.state.ctx.service("search")
    out = await engine.search(q, filters, max(1, min(limit, 100)), max(0, offset), debug)
    body: dict[str, Any] = {
        "query": out.query,
        "items": out.items,
        "total": out.total,
        "semantic_unavailable": out.semantic_unavailable,
        "highlight_terms": out.highlight_terms,
    }
    if debug:
        body["debug"] = out.debug
    return body
