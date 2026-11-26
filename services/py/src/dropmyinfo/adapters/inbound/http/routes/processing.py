"""설정 > 처리 (Phase 39, FR-OPS-003·005, FR-EXT-009, NFR-REL-004).

- GET /processing/overview: 연결 파일 수·읽은 텍스트 수·형식별 처리기 역할·재색인 예상 시간·파서가 바뀐 자료 수
- POST /processing/reindex: 전체 재색인(검색 색인만 다시, 원본·추출 결과는 그대로)
- POST /processing/reprocess-stale: 파서 판이 바뀐 자료만 다시 추출
"""

from __future__ import annotations

from functools import cache
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

router = APIRouter(prefix="/api/v1")

EMBED_CHUNKS_PER_S = 6.5  # 설계서 11.6 측정값(CPU, e5-base)
INDEX_ITEMS_PER_S = 20.0

ROLES = [
    ("문서", "PDF·Word·PowerPoint", "본문·쪽·슬라이드 위치를 읽는다. 스캔 PDF는 OCR"),
    ("표·스프레드시트", "Excel·CSV", "시트·셀 범위를 읽는다"),
    ("이미지", "JPG·PNG·WEBP·GIF", "한국어·영어 OCR로 글자를 읽는다"),
    ("텍스트·메모", "TXT·Markdown·직접 작성 메모", "본문과 줄 위치를 읽는다"),
    ("기타", "그 밖의 형식", "Tika로 읽을 수 있는 만큼 읽고, 못 읽으면 파일명·경로만 검색"),
]


@cache
def current_parsers() -> dict[str, str]:
    """지금 worker가 쓰는 추출기 판 {이름: 판}. worker와 같은 등록부에서 만든다."""
    from dropmyinfo.adapters.outbound.extractors.defaults import all_extractors

    return {str(e.name): str(e.version) for e in all_extractors()}


def parse_extract_version(v: str) -> dict[str, str]:
    """'extract:markdown@1.0.0,pdf@1.0.0' → {'markdown': '1.0.0', 'pdf': '1.0.0'} (뒤의 '|url@1' 같은 꼬리는 버린다)"""
    body = v.split("|", 1)[0].removeprefix("extract:")
    out = {}
    for part in body.split(","):
        name, _, ver = part.partition("@")
        if name:
            out[name] = ver
    return out


def is_stale(recorded: str, current: dict[str, str]) -> bool:
    """기록된 추출기 중 지금 판과 다른 것이 있으면 다시 추출할 대상이다(새로 생긴 추출기는 대상이 아니다)."""
    return any(
        name in current and current[name] != ver for name, ver in parse_extract_version(recorded).items()
    )


async def _stale_items(conn: Any) -> list[Any]:
    rows = await conn.execute(
        text(
            "SELECT DISTINCT ON (i.id) i.id, o.processor_version FROM items i "
            "JOIN job_step_outputs o ON o.version_id = i.current_version_id AND o.step = 'extract' "
            "WHERE i.deleted_at IS NULL ORDER BY i.id"
        )
    )
    cur = current_parsers()
    return [r.id for r in rows if is_stale(r.processor_version, cur)]


@router.get("/processing/overview")
async def overview(request: Request) -> dict[str, Any]:
    async with request.app.state.ctx.service("engine").connect() as conn:
        r = (
            await conn.execute(
                text(
                    "SELECT count(*) FILTER (WHERE deleted_at IS NULL) AS items, "
                    "count(*) FILTER (WHERE deleted_at IS NULL AND EXISTS (SELECT 1 FROM chunks c "
                    "  WHERE c.item_id = items.id AND c.is_current)) AS readable FROM items"
                )
            )
        ).one()
        chunks = (await conn.execute(text("SELECT count(*) FROM chunks WHERE is_current"))).scalar() or 0
        by_cluster = {
            row.format_cluster: int(row.n)
            for row in await conn.execute(
                text("SELECT format_cluster, count(*) AS n FROM items WHERE deleted_at IS NULL GROUP BY 1")
            )
        }
        stale = await _stale_items(conn)
    keys = ["documents", "sheets", "images", "notes", "other"]
    return {
        "item_count": int(r.items),
        "readable_count": int(r.readable),
        "chunk_count": int(chunks),
        "roles": [
            {"cluster": k, "title": t, "formats": f, "role": role, "count": by_cluster.get(k, 0)}
            for k, (t, f, role) in zip(keys, ROLES, strict=True)
        ],
        "reindex_estimate_s": round(chunks / EMBED_CHUNKS_PER_S + int(r.items) / INDEX_ITEMS_PER_S),
        "parsers": current_parsers(),
        "stale_parser_items": len(stale),
    }


class ReindexIn(BaseModel):
    item_ids: list[UUID] | None = Field(default=None, max_length=500)


@router.post("/processing/reindex", status_code=202)
async def reindex(request: Request, body: ReindexIn | None = None) -> dict[str, Any]:
    """재색인: 원본과 추출 결과는 그대로 두고 검색 색인(청크·검색 필드·임베딩)만 다시 만든다. item_ids가 없으면 전체."""
    ctx = request.app.state.ctx
    ids = body.item_ids if body else None
    result: dict[str, Any] = await ctx.service("job_commands").reindex(
        ctx.clock(), only_missing=False, item_ids=ids
    )
    return result


@router.post("/processing/reprocess-stale", status_code=202)
async def reprocess_stale(request: Request) -> dict[str, Any]:
    ctx = request.app.state.ctx
    async with ctx.service("engine").connect() as conn:
        ids = await _stale_items(conn)
    done = 0
    for item_id in ids:
        try:
            await ctx.service("job_commands").reprocess(item_id, ctx.clock())
            done += 1
        except Exception:  # noqa: S112 - 처리 중인 자료 등은 건너뛴다
            continue
    return {"queued": done, "stale": len(ids)}
