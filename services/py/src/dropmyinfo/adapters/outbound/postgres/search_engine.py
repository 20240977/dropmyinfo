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
import os
import re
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
from dropmyinfo.domain.search_text import compact, content_words, index_tokens, normalize

CANDIDATES = 100
META_CANDIDATES = 50
EF_SEARCH = int(
    os.environ.get("DMI_HNSW_EF_SEARCH", "100")
)  # e5 벡터는 유사도 폭이 좁아 후보를 넉넉히 본다(설계서 11.8)
# 키워드: 구 일치만으로 이만큼 모이면 AND·OR 단계는 건너뛴다. 순위 계산은 일치 후보 SCAN_CAP개 안에서만
KEYWORD_ENOUGH = 20
KEYWORD_SCAN_CAP = 2000
TRIGRAM_SCAN_CAP = 1000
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
    item_ids: tuple[UUID, ...] = ()  # 단일 자료·자료 묶음 범위 (질문 범위, FR-RAG-001)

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
        if self.item_ids:
            conds.append("i.id = ANY(:f_items)")
            params["f_items"] = list(self.item_ids)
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
    # AND는 내용어만(조사·어미·의문사 제외) → 자연스러운 질문도 맞는다. 내용어가 없으면 전체 토큰
    core: list[str] = []
    for word in content_words(query):
        core.extend(index_tokens(word))
    core = list(dict.fromkeys(t for t in core if t)) or tokens
    return " & ".join(core), " | ".join(tokens)


def build_phrase_tsquery(query: str) -> str | None:
    """붙어 있는 표현을 먼저 찾는 구(phrase) 질의: 한글은 띄어쓰기를 무시한 bigram을 <->로 잇고 영문·숫자는 &.

    색인 토큰도 띄어쓰기를 지운 문자열에서 bigram을 차례로 뽑으므로 "소켓 서버"는 '소켓 <-> 켓서 <-> 서버'로
    원문에서 두 단어가 이어 나오는 청크만 맞는다. bigram이 2개 이상인 한글 구간이 없으면 None.
    """
    norm = normalize(query)
    words = [t for t in index_tokens(norm) if not ("가" <= t[0] <= "힣")]
    chains = []
    for run in re.findall(r"[가-힣]+", compact(norm)):
        grams = [run[i : i + 2] for i in range(len(run) - 1)]
        if len(grams) >= 2:
            chains.append("(" + " <-> ".join(grams) + ")")
    if not chains:
        return None
    return " & ".join(chains + list(dict.fromkeys(words)))


@dataclass
class SearchOutcome:
    query: str
    items: list[dict[str, Any]]
    total: int
    semantic_unavailable: bool
    highlight_terms: list[str]
    debug: dict[str, Any] = field(default_factory=dict)
    # 청크 id → 이 청크를 찾은 경로(K·T·V). 질문 근거 판정에 쓴다 (키워드·의미 경로로 찾은 청크만 근거)
    chunk_paths: dict[str, list[str]] = field(default_factory=dict)
    chunk_sims: dict[str, float] = field(default_factory=dict)  # 의미 경로 코사인 유사도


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

    async def _rows(self, sql: str, params: dict[str, Any], setup: tuple[str, ...] = ()) -> list[Any]:
        async with self._engine.connect() as conn:
            for stmt in setup:
                await conn.execute(text(stmt))
            return list(await conn.execute(text(sql), params))

    async def _keyword(
        self, tsq_phrase: str | None, tsq_and: str | None, tsq_or: str | None, where: str, p: dict[str, Any]
    ) -> tuple[list[Any], bool]:
        """(결과, OR 단계 결과인지). 구 일치 → 단어 AND 순서로 결과가 모자랄 때만 다음 단계를 쓰고, 그래도 없으면 단어 OR.

        순위(ts_rank_cd)는 일치 청크마다 tsvector를 읽어야 해 비싸다. 흔한 단어는 수만 건이 맞으므로
        일치 후보를 KEYWORD_SCAN_CAP개까지만 모은 뒤 그 안에서 순위를 매긴다 (NFR-PERF-002).
        """
        sql = (
            "WITH m AS (SELECT c.id, c.item_id, c.tsv FROM chunks c JOIN items i ON i.id = c.item_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            f"WHERE c.is_current AND c.tsv @@ to_tsquery('simple', :tsq) AND {where} LIMIT :cap) "
            "SELECT id, item_id FROM m ORDER BY ts_rank_cd(tsv, to_tsquery('simple', :tsq)) DESC, id LIMIT :n"
        )
        rows: list[Any] = []
        seen: set[Any] = set()
        weak = False
        for stage, tsq in (("phrase", tsq_phrase), ("and", tsq_and), ("or", tsq_or)):
            if not tsq or len(rows) >= KEYWORD_ENOUGH or (stage == "or" and rows):
                continue  # OR(단어 하나만 맞아도 됨)는 앞 단계가 하나도 못 찾았을 때만
            weak = stage == "or"
            for r in await self._rows(sql, {**p, "tsq": tsq, "n": CANDIDATES, "cap": KEYWORD_SCAN_CAP}):
                if r.id not in seen and len(rows) < CANDIDATES:
                    seen.add(r.id)
                    rows.append(r)
        return rows, weak and bool(rows)

    async def _trigram(self, q_norm: str, where: str, p: dict[str, Any]) -> list[Any]:
        """1글자 오타용. 후보를 TRIGRAM_SCAN_CAP개로 제한한 뒤 유사도를 계산한다 (긴 본문 비교가 비싸다)."""
        if len(q_norm.replace(" ", "")) < 3:
            return []
        sql = (
            "WITH m AS (SELECT c.id, c.item_id, c.text_norm FROM chunks c JOIN items i ON i.id = c.item_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            f"WHERE c.is_current AND c.text_norm %> :qn AND {where} LIMIT :cap) "
            "SELECT id, item_id FROM m WHERE :qn <% text_norm "
            "ORDER BY word_similarity(:qn, text_norm) DESC, id LIMIT :n"
        )
        return await self._rows(sql, {**p, "qn": q_norm, "n": CANDIDATES, "cap": TRIGRAM_SCAN_CAP})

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
            "SELECT c.id, c.item_id, 1 - (e.embedding <=> CAST(:v AS vector)) AS sim FROM chunk_embeddings e JOIN chunks c ON c.id = e.chunk_id "  # noqa: S608 — 고정 조각과 바인드 변수만 조합
            "JOIN items i ON i.id = c.item_id "
            f"WHERE e.model_version = :m AND c.is_current AND {where} "
            "ORDER BY e.embedding <=> CAST(:v AS vector) LIMIT :n"
        )
        # 거리 조건을 SQL에 넣으면 HNSW가 고른 후보(ef_search개)가 모두 걸러져 0건이 될 수 있다(비슷한 벡터가 많은 큰 문서).
        # 반복 스캔(pgvector 0.8)으로 필터를 통과한 가까운 이웃을 채운 뒤, 유사도 하한은 여기서 적용한다
        rows = await self._rows(
            sql,
            {**p, "m": model, "v": vec, "n": CANDIDATES},
            (f"SET hnsw.ef_search = {EF_SEARCH}", "SET hnsw.iterative_scan = relaxed_order"),
        )
        rows = sorted((r for r in rows if r.sim >= SEMANTIC_MIN_SIM), key=lambda r: -r.sim)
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
        tsq_phrase = build_phrase_tsquery(query)
        (k_rows, k_weak), t_rows, (v_rows, sem_off), m_rows = await asyncio.gather(
            self._keyword(tsq_phrase, tsq_and, tsq_or, where, p),
            self._trigram(q_norm, where, p),
            self._semantic(query, where, p),
            self._metadata(tsq_or, q_norm, where, p),
        )
        # 단어 하나만 맞은 OR 결과는 'KO'(약한 일치)로 구분한다: 순위에는 쓰되 질문 근거로는 쓰지 않는다
        paths = {
            "KO" if k_weak else "K": [r.id for r in k_rows],
            "T": [r.id for r in t_rows],
            "V": [r.id for r in v_rows],
        }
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
        chunk_paths: dict[str, list[str]] = {}
        for name, ids in paths.items():
            for cid in ids:
                chunk_paths.setdefault(str(cid), []).append(name)
        sims = {str(r.id): float(r.sim) for r in v_rows}
        return SearchOutcome(query, items, len(ranked), sem_off, terms, dbg, chunk_paths, sims)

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
