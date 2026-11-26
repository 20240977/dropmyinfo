"""자료·작업 목록 읽기 모델 (구현설계서 15.3, PRD UI-11.1·11.3)."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from dropmyinfo.domain.document import location_label
from dropmyinfo.domain.states import (
    UI_STEP_LABELS,
    AiState,
    InboxFilter,
    ProcessingState,
    inbox_states,
    ui_step,
    user_status,
)
from dropmyinfo.domain.viewer import original_delivery, viewer_kind

KIND_LABEL = {
    "file": "실제 로컬 파일",
    "markdown": "실제 로컬 파일",
    "note": "직접 작성 메모",
    "url": "사용자가 저장한 URL",
}
DEFAULT_DOMAIN = {"file": "로컬", "markdown": "로컬", "note": "사용자 작성", "url": "사용자 입력"}
STEP_MESSAGE = {
    0: "접수됨",
    1: "원본 저장됨",
    2: "내용 추출·OCR 중",
    3: "검색 색인 만드는 중",
    4: "요약·자동 분류 대기",
    5: "검색 가능",
}


def badge_class(state: str) -> str:
    """프로토타입 stateBadge 클래스: ''(완료)·processing·partial·failed."""
    if state in ("READY", "SEARCHABLE"):
        return ""
    if state in ("PARTIAL_READY", "UNSUPPORTED"):
        return "partial"
    if state in ("RETRYABLE_FAILED", "PERMANENT_FAILED", "QUARANTINED", "NEEDS_PASSWORD"):
        return "failed"
    return "processing"


def encode_cursor(ts: datetime, item_id: UUID) -> str:
    return base64.urlsafe_b64encode(json.dumps([ts.isoformat(), str(item_id)]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    ts, iid = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    return datetime.fromisoformat(ts), UUID(iid)


ITEM_SELECT = """
SELECT i.id, i.display_title, i.item_kind, i.ext, i.format_cluster, i.processing_state, i.ai_state, i.saved_at,
       i.updated_at, i.local_summary, i.domain_label, i.sensitivity, i.deleted_at,
       v.original_name, v.relative_path, v.source_modified_at, v.blob_sha256, v.version_no, b.size_bytes, b.mime,
       COALESCE((SELECT array_agg(DISTINCT t.name) FROM item_tags it JOIN tags t ON t.id = it.tag_id
                 WHERE it.item_id = i.id), '{}') AS tags,
       j.id AS job_id, j.state AS job_state, j.failed_step, j.error_code, j.user_error_message, j.retryable,
       j.progress_current, j.progress_total
FROM items i
JOIN item_versions v ON v.id = i.current_version_id
LEFT JOIN blobs b ON b.sha256 = v.blob_sha256
LEFT JOIN LATERAL (SELECT * FROM jobs WHERE item_id = i.id ORDER BY created_at DESC LIMIT 1) j ON true
"""


def item_row(r: Any, previews_has: set[str] | None = None) -> dict[str, Any]:
    state = ProcessingState(r.processing_state)
    ai = AiState(r.ai_state)
    step = ui_step(state, ai, r.failed_step)
    thumb = (
        f"/api/v1/items/{r.id}/thumbnail"
        if r.blob_sha256 and (previews_has is None or r.blob_sha256 in previews_has)
        else None
    )
    return {
        "id": str(r.id),
        "display_title": r.display_title,
        "original_name": r.original_name,
        "relative_path": r.relative_path or r.original_name,
        "ext": r.ext,
        "format_cluster": r.format_cluster,
        "item_kind": r.item_kind,
        "kind_label": KIND_LABEL.get(r.item_kind, "실제 로컬 파일"),
        "domain_label": r.domain_label or DEFAULT_DOMAIN.get(r.item_kind, "로컬"),
        "domain_class": "idea" if r.item_kind == "note" else "",
        "tags": sorted(r.tags or []) or [r.ext],
        "saved_at": r.saved_at.isoformat(),
        "updated_at": r.updated_at.isoformat(),
        "source_modified_at": r.source_modified_at.isoformat() if r.source_modified_at else None,
        "size_bytes": r.size_bytes or 0,
        "mime": r.mime,
        "summary": r.local_summary or "",
        "processing_state": state.value,
        "ai_state": ai.value,
        "user_status": user_status(state, ai),
        "badge": badge_class(state.value),
        "ui_step": step,
        "progress": None,
        "thumbnail_url": thumb,
        "sensitivity": r.sensitivity,
        "version_no": r.version_no,
        "job_id": str(r.job_id) if r.job_id else None,
        "can_retry": bool(r.job_state == "failed" and r.retryable),
        "error_code": r.error_code,
        "user_error_message": r.user_error_message,
        "deleted": r.deleted_at is not None,
    }


class ItemQueries:
    def __init__(self, engine: AsyncEngine, previews_dir: Any = None) -> None:
        self._engine = engine
        self._previews = previews_dir

    def _thumbs(self, rows: list[Any]) -> set[str] | None:
        if self._previews is None:
            return None
        return {
            r.blob_sha256
            for r in rows
            if r.blob_sha256 and (self._previews / r.blob_sha256 / "thumb.png").is_file()
        }

    async def list_items(
        self, status: str = "all", sort: str = "saved", cursor: str | None = None, limit: int = 50,
        trashed: bool = False,
    ) -> dict[str, Any]:  # fmt: skip
        col = "i.updated_at" if sort == "modified" else "i.saved_at"
        where = ["i.deleted_at IS NOT NULL" if trashed else "i.deleted_at IS NULL"]
        params: dict[str, Any] = {"limit": limit + 1}
        states = inbox_states(InboxFilter(status)) if status in {f.value for f in InboxFilter} else None
        if states is not None:
            where.append("i.processing_state = ANY(:states)")
            params["states"] = [s.value for s in states]
        if cursor:
            ts, iid = decode_cursor(cursor)
            where.append(f"({col}, i.id) < (:cts, :cid)")
            params.update(cts=ts, cid=iid)
        sql = f"{ITEM_SELECT} WHERE {' AND '.join(where)} ORDER BY {col} DESC, i.id DESC LIMIT :limit"
        async with self._engine.connect() as conn:
            rows = list(await conn.execute(text(sql), params))
        more = len(rows) > limit
        rows = rows[:limit]
        thumbs = self._thumbs(rows)
        items = [item_row(r, thumbs) for r in rows]
        last = rows[-1] if rows else None
        next_cursor = (
            encode_cursor(last.updated_at if sort == "modified" else last.saved_at, last.id)
            if more and last
            else None
        )
        return {"items": items, "next_cursor": next_cursor}

    async def get_item(self, item_id: UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            r = (await conn.execute(text(f"{ITEM_SELECT} WHERE i.id = :id"), {"id": item_id})).first()
        if r is None:
            return None
        return item_row(r, self._thumbs([r]))

    async def list_jobs(self, now: datetime, limit: int = 100) -> dict[str, Any]:
        """처리 현황: 요약 카드 4개와 작업 카드 (PRD UI-5.4)."""
        async with self._engine.connect() as conn:
            rows = list(
                await conn.execute(
                    text(
                        """
                        SELECT j.*, i.display_title, i.ext, i.processing_state, i.ai_state
                        FROM jobs j JOIN items i ON i.id = j.item_id
                        WHERE j.kind IN ('ingest', 'reprocess') AND i.deleted_at IS NULL
                        ORDER BY (j.state IN ('queued','running','failed')) DESC, j.created_at DESC LIMIT :n
                        """
                    ),
                    {"n": limit},
                )
            )
            counts = (
                await conn.execute(
                    text(
                        """
                        SELECT
                          count(*) FILTER (WHERE state IN ('queued','running')) AS processing,
                          count(*) FILTER (WHERE state IN ('succeeded','partial') AND finished_at > :since) AS done,
                          count(*) FILTER (WHERE state = 'failed') AS failed
                        FROM (SELECT DISTINCT ON (item_id) * FROM jobs ORDER BY item_id, created_at DESC) last
                        WHERE item_id IN (SELECT id FROM items WHERE deleted_at IS NULL)
                        """
                    ),
                    {"since": now - timedelta(hours=24)},
                )
            ).one()
            total = (await conn.execute(text("SELECT count(*) FROM items WHERE deleted_at IS NULL"))).scalar()
        jobs = []
        for r in rows:
            state = ProcessingState(r.processing_state)
            ai = AiState(r.ai_state)
            step = ui_step(state, ai, r.failed_step)
            status = (
                "failed"
                if r.state == "failed"
                else "done"
                if r.state in ("succeeded", "partial")
                else ("cancelled" if r.state == "cancelled" else "processing")
            )
            progress = 100 if status == "done" else round(step / 5 * 100)
            if status == "processing" and r.progress_total:
                progress = round((step + (r.progress_current or 0) / r.progress_total) / 5 * 100)
            started = r.started_at or r.created_at
            end = r.finished_at or now
            jobs.append(
                {
                    "job_id": str(r.id),
                    "item_id": str(r.item_id),
                    "title": r.display_title,
                    "ext": r.ext,
                    "status": status,
                    "state": r.state,
                    "step": step,
                    "step_labels": list(UI_STEP_LABELS),
                    "stage": r.user_error_message if status == "failed" else user_status(state, ai),
                    "progress": progress,
                    "elapsed_seconds": max(0, int((end - started).total_seconds())),
                    "finished": r.finished_at is not None,
                    "failed_step": r.failed_step,
                    "error_code": r.error_code,
                    "user_error_message": r.user_error_message,
                    "retryable": bool(r.retryable),
                    "can_cancel": r.state in ("queued", "running"),
                    "processing_state": state.value,
                    "original_preserved": True,
                }
            )
        return {
            "summary": {
                "processing": counts.processing,
                "done": counts.done,
                "failed": counts.failed,
                "total": total,
            },
            "jobs": jobs,
        }


MAX_BLOCKS = 20000


class ItemContentQueries:
    """자료 상세 뷰어용 본문 블록과 원본 위치 (구현설계서 15.2)."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def original_ref(self, item_id: UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            r = (
                await conn.execute(
                    text(
                        "SELECT i.ext, i.item_kind, v.original_name, v.blob_sha256 FROM items i "
                        "JOIN item_versions v ON v.id = i.current_version_id WHERE i.id = :id"
                    ),
                    {"id": item_id},
                )
            ).first()
        if r is None:
            return None
        return {
            "ext": r.ext,
            "item_kind": r.item_kind,
            "original_name": r.original_name,
            "sha256": r.blob_sha256,
        }

    async def content(self, item_id: UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            head = (
                await conn.execute(
                    text(
                        "SELECT i.ext, i.item_kind, i.current_version_id, v.version_no, v.original_name "
                        "FROM items i JOIN item_versions v ON v.id = i.current_version_id WHERE i.id = :id"
                    ),
                    {"id": item_id},
                )
            ).first()
            if head is None:
                return None
            rows = list(
                await conn.execute(
                    text(
                        "SELECT id, block_type, text, location, extra FROM content_blocks "
                        "WHERE version_id = :v ORDER BY ordinal LIMIT :n"
                    ),
                    {"v": head.current_version_id, "n": MAX_BLOCKS + 1},
                )
            )
        truncated = len(rows) > MAX_BLOCKS
        rows = rows[:MAX_BLOCKS]
        blocks = []
        pages: set[int] = set()
        sheets: list[str] = []
        slides: set[int] = set()
        for r in rows:
            loc = dict(r.location)
            if loc.get("type") == "pdf_page" and isinstance(loc.get("page"), int):
                pages.add(loc["page"])
            if loc.get("type") == "sheet_range" and loc.get("sheet") not in sheets:
                sheets.append(str(loc.get("sheet")))
            if loc.get("type") == "slide" and isinstance(loc.get("slide"), int):
                slides.add(loc["slide"])
            blocks.append(
                {
                    "id": str(r.id),
                    "type": r.block_type,
                    "text": r.text,
                    "location": loc,
                    "label": location_label(loc),
                    "extra": dict(r.extra) if r.extra else None,
                }
            )
        kind = viewer_kind(head.ext, head.item_kind)
        return {
            "item_id": str(item_id),
            "version_id": str(head.current_version_id),
            "version_no": head.version_no,
            "viewer": kind.value,
            "original_inline": original_delivery(head.ext, head.original_name, False).inline,
            "blocks": blocks,
            "truncated": truncated,
            "metadata": {
                "page_count": max(pages) if pages else None,
                "sheets": sheets,
                "slide_count": max(slides) if slides else None,
                "block_count": len(blocks),
                "char_count": sum(len(b["text"]) for b in blocks),
            },
        }


class GraphQueries:
    """지식 탐험 그래프 조회 (구현설계서 14.1): 군집별 전체 수와 최근 수정 순 상위 노드."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def graph(
        self, cluster: str, per_cluster: int, view: str = "format", focus: list[str] | None = None
    ) -> dict[str, Any]:
        """view='topic'이면 형식 군집에 주제 군집(topics)을 더한다. focus 자료는 상한과 관계없이 노드에 넣는다."""
        from dropmyinfo.domain.graph import GraphNode, build_graph, topic_color
        from dropmyinfo.domain.relations import SIMILAR_SHOW_MIN

        focus_ids = focus or []

        async with self._engine.connect() as conn:
            counts = {
                r.format_cluster: int(r.n)
                for r in await conn.execute(
                    text(
                        "SELECT format_cluster, count(*) AS n FROM items WHERE deleted_at IS NULL "
                        "GROUP BY format_cluster"
                    )
                )
            }
            rows = await conn.execute(
                text(
                    "SELECT * FROM ("
                    "  SELECT i.id, i.format_cluster, i.display_title, i.ext, i.item_kind, "
                    "         v.original_name, v.relative_path, b.size_bytes, "
                    "         COALESCE(v.source_modified_at, i.updated_at) AS modified_at, "
                    "         row_number() OVER (PARTITION BY i.format_cluster "
                    "           ORDER BY COALESCE(v.source_modified_at, i.updated_at) DESC, i.id DESC) AS rn "
                    "  FROM items i JOIN item_versions v ON v.id = i.current_version_id "
                    "  LEFT JOIN blobs b ON b.sha256 = v.blob_sha256 "
                    "  WHERE i.deleted_at IS NULL AND (:c = 'all' OR i.format_cluster = :c)"
                    ") t WHERE rn <= :n OR id = ANY(CAST(:focus AS uuid[])) ORDER BY format_cluster, rn"
                ),
                {"c": cluster, "n": per_cluster, "focus": focus_ids},
            )
            nodes = [
                GraphNode(
                    id=str(r.id),
                    cluster=r.format_cluster,
                    title=r.display_title,
                    ext=r.ext,
                    relative_path=r.relative_path or r.original_name,
                    kind_label=KIND_LABEL.get(r.item_kind, "실제 로컬 파일"),
                    size_bytes=r.size_bytes or 0,
                    modified_at=r.modified_at.isoformat() if r.modified_at else None,
                )
                for r in rows
            ]
            topics: list[dict[str, Any]] = []
            if view == "topic":
                trows = await conn.execute(
                    text(
                        "SELECT g.id, g.name, count(DISTINCT r.source_id) AS n, bool_or(r.provenance = 'user') AS confirmed, "
                        "  bool_or(r.provenance = 'ai') AS inferred "
                        "FROM relations r JOIN graph_entities g ON g.id = r.target_id "
                        "JOIN items i ON i.id = r.source_id AND i.deleted_at IS NULL "
                        "WHERE r.type = 'HAS_TOPIC' GROUP BY g.id, g.name ORDER BY n DESC, max(r.created_at) DESC, g.name LIMIT 12"
                    )
                )
                for k, t in enumerate(trows):
                    members = await conn.execute(
                        text(
                            "SELECT i.id, i.display_title, i.ext, i.item_kind, v.original_name, v.relative_path, "
                            "  b.size_bytes, COALESCE(v.source_modified_at, i.updated_at) AS modified_at, r.provenance "
                            "FROM relations r JOIN items i ON i.id = r.source_id AND i.deleted_at IS NULL "
                            "JOIN item_versions v ON v.id = i.current_version_id "
                            "LEFT JOIN blobs b ON b.sha256 = v.blob_sha256 "
                            "WHERE r.type = 'HAS_TOPIC' AND r.target_id = :t "
                            "ORDER BY modified_at DESC, i.id DESC LIMIT :n"
                        ),
                        {"t": t.id, "n": per_cluster},
                    )
                    tnodes = [
                        {
                            "id": str(m.id),
                            "title": m.display_title,
                            "ext": m.ext,
                            "relative_path": m.relative_path or m.original_name,
                            "kind_label": KIND_LABEL.get(m.item_kind, "실제 로컬 파일"),
                            "size_bytes": m.size_bytes or 0,
                            "modified_at": m.modified_at.isoformat() if m.modified_at else None,
                            "provenance": m.provenance,
                        }
                        for m in members
                    ]
                    topics.append(
                        {
                            "key": f"topic:{t.id}",
                            "title": t.name,
                            "color": topic_color(k),
                            "count": int(t.n),
                            "hidden_node_count": int(t.n) - len(tnodes),
                            "confirmed": bool(t.confirmed),
                            "inferred": bool(t.inferred),
                            "nodes": tnodes,
                        }
                    )
            shown = {n.id for n in nodes} | {n["id"] for t in topics for n in t["nodes"]}
            links = []
            if shown:
                lrows = await conn.execute(
                    text(
                        "SELECT source_id, target_id, weight, reason FROM relations WHERE type = 'SIMILAR_TO' "
                        "AND weight >= :min AND source_id = ANY(CAST(:ids AS uuid[])) "
                        "AND target_id = ANY(CAST(:ids AS uuid[]))"
                    ),
                    {"min": SIMILAR_SHOW_MIN, "ids": list(shown)},
                )
                links = [
                    {"source": str(r.source_id), "target": str(r.target_id), "type": "SIMILAR_TO",
                     "weight": float(r.weight), "reason": r.reason}
                    for r in lrows
                ]  # fmt: skip
        g = build_graph(counts, nodes, cluster)
        return {**g, "view": view, "topics": topics, "links": links}

    async def item_relations(self, item_id: UUID) -> list[dict[str, Any]]:
        from dropmyinfo.adapters.outbound.postgres.relations_store import item_relations

        async with self._engine.connect() as conn:
            result: list[dict[str, Any]] = await conn.run_sync(lambda c: item_relations(c, item_id))
            return result
