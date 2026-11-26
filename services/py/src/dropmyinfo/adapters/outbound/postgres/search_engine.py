"""혼합 검색 엔진 (구현설계서 11.3·11.4, Phase 21).

후보 경로 4개를 각각 다른 연결에서 병렬로 실행한다.
- K: 키워드·한글 bigram (chunks.tsv, ts_rank_cd). 단어마다의 토큰을 AND, 결과가 없으면 OR로 한 번 더
- T: trigram (word_similarity, 3글자 이상 질의만) → 1글자 오타 대응
- V: 의미 (pgvector HNSW, ef_search=80). 임베딩 서비스가 없으면 빼고 semantic_unavailable=true
- M: 자료 메타데이터 (제목·파일명·경로·태그·메모)
사용자 필터는 모든 경로의 WHERE에 들어간다 (AI 추정보다 우선, PRD 14.2).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from dropmyinfo.adapters.outbound.postgres.item_queries import ITEM_SELECT, item_row
from dropmyinfo.application.ports.embedding import EmbeddingProvider, EmbeddingUnavailable
from dropmyinfo.domain.document import location_label
from dropmyinfo.domain.ranking import ItemMeta, aggregate, highlight_terms, rrf, snippet
from dropmyinfo.domain.search_text import index_tokens, normalize

CANDIDATES = 100
META_CANDIDATES = 50
EF_SEARCH = 80
# e5-base 코사인 유사도 하한: 정답 쌍 최소 0.79, 무관한 쌍 평균 0.76 (설계서 11.6 측정). 이보다 낮으면 의미 후보에서 뺀다
SEMANTIC_MIN_SIM = 0.79
CLUSTERS = frozenset({"documents", "sheets", "images", "notes", "other"})
KINDS = frozenset({"file", "markdown", "note", "url"})


@dataclass(frozen=True)
class SearchFilters:
    clusters: tuple[str, ...] = ()
    exts: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ()
    saved_from: datetime | None = None
    saved_to: datetime | None = None
    source_id: UUID | None = None

    def where(self) -> tuple[str, dict[str, Any]]:
        conds = ["i.deleted_at IS NULL"]
        params: dict[str, Any] = {}
        if self.clusters:
            conds.append("i.format_cluster = ANY(:f_clusters)")
            params["f_clusters"] = [c for c in self.clusters if c in CLUSTERS]
        if self.exts:
            conds.append("i.ext = ANY(:f_exts)")
            params["f_exts"] = [e.upper() for e in self.exts]
        if self.kinds:
            conds.append("i.item_kind = ANY(:f_kinds)")
            params["f_kinds"] = [k for k in self.kinds if k in KINDS]
        if self.saved_from:
            conds.append("i.saved_at >= :f_from")
            params["f_from"] = self.saved_from
        if self.saved_to:
            conds.append("i.saved_at < :f_to")
            params["f_to"] = self.saved_to
        if self.source_id:
            conds.append(
                "EXISTS (SELECT 1 FROM item_sources s WHERE s.item_id = i.id AND s.source_id = :f_src)"
            )
            params["f_src"] = self.source_id
        return " AND ".join(conds), params


def build_tsqueries(query: str) -> tuple[str | None, str | None]:
    """(AND 질의, OR 질의). 단어 사이 bigram(띄어쓰기를 넘는 bigram)은 요구하지 않는다."""
    tokens: list[str] = []
    for word in normalize(query).split(" "):
        tokens.extend(index_tokens(word))
    tokens = list(dict.fromkeys(t for t in tokens if t))
    if not tokens:
        return None, None
    return " & ".join(tokens), " | ".join(tokens)


@dataclass
class SearchOutcome:
    query: str
    items: list[dict[str, Any]]
    total: int
    semantic_unavailable: bool
    highlight_terms: list[str]
    debug: dict[str, Any] = field(default_factory=dict)


class SearchEngine:
    def __init__(
        self,
        engine: AsyncEngine,
        embeddings: EmbeddingProvider | None,
        clock: Callable[[], datetime],
    ) -> None:
        self._engine = engine
        self._embeddings = embeddings
        self._clock = clock

    async def _rows(self, sql: str, params: dict[str, Any], setup: str | None = None) -> list[Any]:
        async with self._engine.connect() as conn:
            if setup:
                await conn.execute(text(setup))
            return list(await conn.execute(text(sql), params))

    async def _keyword(
        self, tsq_and: str | None, tsq_or: str | None, where: str, p: dict[str, Any]
    ) -> list[Any]:
        if not tsq_and:
            return []
        sql = (
            "SELECT c.id, c.item_id FROM chunks c JOIN items i ON i.id = c.item_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            f"WHERE c.is_current AND c.tsv @@ to_tsquery('simple', :tsq) AND {where} "
            "ORDER BY ts_rank_cd(c.tsv, to_tsquery('simple', :tsq)) DESC, c.id LIMIT :n"
        )
        rows = await self._rows(sql, {**p, "tsq": tsq_and, "n": CANDIDATES})
        if not rows and tsq_or and tsq_or != tsq_and:
            rows = await self._rows(sql, {**p, "tsq": tsq_or, "n": CANDIDATES})
        return rows

    async def _trigram(self, q_norm: str, where: str, p: dict[str, Any]) -> list[Any]:
        if len(q_norm.replace(" ", "")) < 3:
            return []
        sql = (
            "SELECT c.id, c.item_id FROM chunks c JOIN items i ON i.id = c.item_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            f"WHERE c.is_current AND :qn <% c.text_norm AND {where} "
            "ORDER BY word_similarity(:qn, c.text_norm) DESC, c.id LIMIT :n"
        )
        return await self._rows(sql, {**p, "qn": q_norm, "n": CANDIDATES})

    async def _semantic(self, query: str, where: str, p: dict[str, Any]) -> tuple[list[Any], bool]:
        if self._embeddings is None:
            return [], True
        try:
            model = await asyncio.to_thread(self._embeddings.model_version)
            emb = await asyncio.to_thread(self._embeddings.embed, [query], "query")
        except EmbeddingUnavailable:
            return [], True
        vec = "[" + ",".join(f"{x:.6f}" for x in emb.vectors[0]) + "]"
        sql = (
            "SELECT c.id, c.item_id FROM chunk_embeddings e JOIN chunks c ON c.id = e.chunk_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            "JOIN items i ON i.id = c.item_id "
            f"WHERE e.model_version = :m AND c.is_current AND (e.embedding <=> CAST(:v AS vector)) <= :maxd AND {where} "
            "ORDER BY e.embedding <=> CAST(:v AS vector) LIMIT :n"
        )
        rows = await self._rows(
            sql,
            {**p, "m": model, "v": vec, "n": CANDIDATES, "maxd": 1 - SEMANTIC_MIN_SIM},
            f"SET hnsw.ef_search = {EF_SEARCH}",
        )
        return rows, False

    async def _metadata(self, tsq_or: str | None, q_norm: str, where: str, p: dict[str, Any]) -> list[Any]:
        if not q_norm:
            return []
        conds = []
        if tsq_or:
            conds.append("f.tsv @@ to_tsquery('simple', :tsq)")
        conds.append(
            ":qn <% (f.title_norm || ' ' || f.filename_norm || ' ' || f.path_norm || ' ' || f.tags_norm)"
        )
        rank = (
            "GREATEST(" + ("ts_rank_cd(f.tsv, to_tsquery('simple', :tsq)), " if tsq_or else "")
            + "word_similarity(:qn, f.title_norm || ' ' || f.filename_norm || ' ' || f.path_norm || ' ' || f.tags_norm))"
        )  # fmt: skip
        sql = (
            "SELECT f.item_id FROM item_search_fields f JOIN items i ON i.id = f.item_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            f"WHERE ({' OR '.join(conds)}) AND {where} ORDER BY {rank} DESC, f.item_id LIMIT :n"
        )
        return await self._rows(sql, {**p, "tsq": tsq_or, "qn": q_norm, "n": META_CANDIDATES})

    async def search(
        self,
        query: str,
        filters: SearchFilters | None = None,
        limit: int = 20,
        offset: int = 0,
        debug: bool = False,
    ) -> SearchOutcome:
        query = query.strip()[:500]
        q_norm = normalize(query)
        terms = highlight_terms(query)
        if not q_norm:
            return SearchOutcome(query, [], 0, False, terms)
        where, p = (filters or SearchFilters()).where()
        tsq_and, tsq_or = build_tsqueries(query)
        k_rows, t_rows, (v_rows, sem_off), m_rows = await asyncio.gather(
            self._keyword(tsq_and, tsq_or, where, p),
            self._trigram(q_norm, where, p),
            self._semantic(query, where, p),
            self._metadata(tsq_or, q_norm, where, p),
        )
        paths = {"K": [r.id for r in k_rows], "T": [r.id for r in t_rows], "V": [r.id for r in v_rows]}
        chunk_item = {r.id: r.item_id for rows in (k_rows, t_rows, v_rows) for r in rows}
        chunk_scores = rrf(paths)
        meta_ranked = [r.item_id for r in m_rows]
        item_ids = list({*chunk_item.values(), *meta_ranked})
        meta = await self._item_meta(item_ids)
        ranked = aggregate(chunk_scores, chunk_item, meta_ranked, meta, query, self._clock())
        page = ranked[offset : offset + limit]
        items = await self._render(page, terms)
        dbg: dict[str, Any] = {}
        if debug:
            pos = {name: {cid: i + 1 for i, cid in enumerate(ids)} for name, ids in paths.items()}
            mpos = {iid: i + 1 for i, iid in enumerate(meta_ranked)}
            dbg = {
                str(s.item_id): {
                    "score": round(s.score, 5),
                    "reasons": s.reasons,
                    "meta_rank": mpos.get(s.item_id),
                    "chunks": {str(c): {n: pos[n].get(c) for n in pos} for c in s.chunk_ids},
                }
                for s in page
            }
        return SearchOutcome(query, items, len(ranked), sem_off, terms, dbg)

    async def _item_meta(self, item_ids: list[Any]) -> dict[Any, ItemMeta]:
        if not item_ids:
            return {}
        rows = await self._rows(
            "SELECT i.id, i.display_title, v.original_name, i.saved_at, "
            "COALESCE(f.tags_norm, '') || ' ' || COALESCE(f.notes_norm, '') AS tags_notes "
            "FROM items i JOIN item_versions v ON v.id = i.current_version_id "
            "LEFT JOIN item_search_fields f ON f.item_id = i.id WHERE i.id = ANY(:ids)",
            {"ids": item_ids},
        )
        return {r.id: ItemMeta(r.display_title, r.original_name, r.tags_notes, r.saved_at) for r in rows}

    async def _render(self, page: list[Any], terms: list[str]) -> list[dict[str, Any]]:
        if not page:
            return []
        ids = [s.item_id for s in page]
        chunk_ids = [c for s in page for c in s.chunk_ids]
        async with self._engine.connect() as conn:
            item_rows = {
                r.id: r
                for r in await conn.execute(text(f"{ITEM_SELECT} WHERE i.id = ANY(:ids)"), {"ids": ids})
            }
            chunk_rows = {
                r.id: r
                for r in await conn.execute(
                    text("SELECT id, block_ids, location, text FROM chunks WHERE id = ANY(:ids)"),
                    {"ids": chunk_ids},
                )
            }
        out: list[dict[str, Any]] = []
        for s in page:
            r = item_rows.get(s.item_id)
            if r is None:
                continue
            matches = []
            for cid in s.chunk_ids:
                c = chunk_rows.get(cid)
                if c is None:
                    continue
                loc = dict(c.location)
                matches.append(
                    {
                        "chunk_id": str(c.id),
                        "block_id": str(c.block_ids[0]) if c.block_ids else None,
                        "location": loc,
                        "location_label": location_label(loc),
                        "snippet": snippet(c.text, terms),
                    }
                )
            out.append({**item_row(r), "matches": matches, "match_reasons": s.reasons})
        return out
