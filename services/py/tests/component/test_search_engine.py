"""혼합 검색 엔진(PostgreSQL): 키워드·trigram·메타데이터·의미 경로, 필터 우선, 스니펫·위치 (Phase 21)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from dropmyinfo.adapters.outbound.postgres.content_repo import PgContentRepository
from dropmyinfo.adapters.outbound.postgres.db import make_engine
from dropmyinfo.adapters.outbound.postgres.job_store import sync_engine
from dropmyinfo.adapters.outbound.postgres.search_engine import SearchEngine, SearchFilters, build_tsqueries
from dropmyinfo.adapters.outbound.postgres.search_index import PgEmbeddingStore, PgSearchIndex
from dropmyinfo.application.ports.embedding import Embeddings, EmbeddingUnavailable
from dropmyinfo.bootstrap.migrate import run_migrations
from dropmyinfo.domain.chunking import chunk_blocks
from dropmyinfo.domain.document import Block

pytestmark = pytest.mark.component
NOW = datetime(2026, 11, 26, 12, tzinfo=UTC)


def add_item(
    e: Any,
    title: str,
    name: str,
    blocks: list[Block],
    cluster: str = "documents",
    ext: str = "PDF",
    age_days: int = 1,
) -> UUID:
    item, version = uuid4(), uuid4()
    sha = uuid4().hex * 2
    saved = NOW - timedelta(days=age_days)
    with e.begin() as c:
        c.execute(
            text("INSERT INTO blobs (sha256,size_bytes,mime,storage_path) VALUES (:s,1,'x','x')"), {"s": sha}
        )
        c.execute(
            text(
                "INSERT INTO items (id,item_kind,format_cluster,ext,system_title,processing_state,saved_at,updated_at)"
                " VALUES (:i,'file',:cl,:ext,:t,'READY',:n,:n)"
            ),
            {"i": item, "cl": cluster, "ext": ext, "t": title, "n": saved},
        )
        c.execute(
            text(
                "INSERT INTO item_versions (id,item_id,version_no,blob_sha256,original_name,relative_path,created_by,created_at)"
                " VALUES (:v,:i,1,:s,:name,:name,'system',:n)"
            ),
            {"v": version, "i": item, "s": sha, "n": saved, "name": name},
        )
        c.execute(text("UPDATE items SET current_version_id = :v WHERE id = :i"), {"v": version, "i": item})
    repo = PgContentRepository(e)
    repo.replace_blocks(item, version, "normalize@1", blocks, "요약", False, NOW)
    PgSearchIndex(e).replace_chunks(item, version, chunk_blocks(repo.load_blocks(version)), NOW)
    return item


class FakeEmbeddings:
    """'의미' 흉내: 질의와 청크에 같은 주제 단어가 있으면 같은 방향 벡터."""

    TOPICS = ("소켓", "시험", "여행")

    def __init__(self, up: bool = True) -> None:
        self.up = up

    def model_version(self) -> str:
        if not self.up:
            raise EmbeddingUnavailable("down")
        return "fake@1"

    def _vec(self, t: str) -> list[float]:
        v = [0.0] * 768
        for i, topic in enumerate(self.TOPICS):
            if topic in t or (topic == "소켓" and "여러 접속" in t):
                v[i] = 1.0
        v[767] = 0.01
        return v

    def embed(self, texts: list[str], kind: Literal["passage", "query"] = "passage") -> Embeddings:
        return Embeddings("fake@1", 768, [self._vec(t) for t in texts])


@pytest.fixture
def env(pg_url: str) -> Any:
    run_migrations(pg_url)
    e = sync_engine(pg_url)
    with e.begin() as c:
        c.execute(
            text(
                "TRUNCATE chunk_embeddings, item_search_fields, chunks, content_blocks, user_annotations, item_tags, "
                "events, job_step_outputs, jobs, item_sources, item_versions, items, blobs CASCADE"
            )
        )
    net = add_item(
        e,
        "네트워크 프로그래밍 과제",
        "week12.pdf",
        [
            Block("paragraph", "1쪽 소개 " * 10, {"type": "pdf_page", "page": 1}),
            Block(
                "paragraph",
                "4쪽: 네트워크프로그래밍 소켓 서버 구현과 TCP 연결 처리",
                {"type": "pdf_page", "page": 4},
            ),
        ],
    )
    sheet = add_item(
        e,
        "성적표",
        "scores.xlsx",
        [
            Block(
                "sheet_range",
                "이름 | 과제\n김 | 소켓 서버 제출",
                {"type": "sheet_range", "sheet": "Sheet1", "range": "B12:D18"},
            )
        ],
        cluster="sheets",
        ext="XLSX",
    )
    trip = add_item(
        e,
        "제주 일정",
        "제주여행_계획.md",
        [Block("paragraph", "성산일출봉과 우도 여행", {"type": "text_lines", "start": 1, "end": 1})],
        cluster="notes",
        ext="MD",
    )
    store = PgEmbeddingStore(e)
    fake = FakeEmbeddings()
    for iid in (net, sheet, trip):
        with e.connect() as c:
            vid = c.execute(text("SELECT current_version_id FROM items WHERE id = :i"), {"i": iid}).scalar()
        pend = store.pending_chunks(vid, "fake@1")
        store.save(
            "fake@1", list(zip([p[0] for p in pend], fake.embed([p[1] for p in pend]).vectors, strict=True))
        )
    return {"url": pg_url, "net": net, "sheet": sheet, "trip": trip}


def run(env: Any, q: str, embeddings: Any = None, **kw: Any) -> Any:
    async def go() -> Any:
        engine = make_engine(env["url"])
        try:
            return await SearchEngine(engine, embeddings, lambda: NOW).search(q, **kw)
        finally:
            await engine.dispose()

    return asyncio.run(go())


def ids(out: Any) -> list[str]:
    return [i["id"] for i in out.items]


def test_tsquery_does_not_require_cross_space_bigrams() -> None:
    a, o = build_tsqueries("소켓 서버")
    assert a == "소켓 & 서버" and o == "소켓 | 서버"
    assert build_tsqueries("!!!") == (None, None)


def test_two_char_hangul_and_location_snippet(env: Any) -> None:
    out = run(env, "소켓")
    assert out.semantic_unavailable is True  # 임베딩 없이도 키워드 검색은 된다
    assert set(ids(out)) >= {str(env["net"]), str(env["sheet"])}
    net = next(i for i in out.items if i["id"] == str(env["net"]))
    assert net["matches"][0]["location_label"] == "PDF 4쪽"
    assert "소켓" in net["matches"][0]["snippet"]
    sheet = next(i for i in out.items if i["id"] == str(env["sheet"]))
    assert sheet["matches"][0]["location_label"] == "Sheet1!B12:D18"
    assert len(net["matches"]) <= 3


def test_spacing_and_one_char_typo(env: Any) -> None:
    assert ids(run(env, "네트워크 프로그래밍"))[0] == str(env["net"])
    assert ids(run(env, "네트워크프로그래밍"))[0] == str(env["net"])
    assert str(env["net"]) in ids(run(env, "네트워크 프로그레밍"))  # 1글자 오타 → trigram


def test_filters_apply_before_ranking(env: Any) -> None:
    out = run(env, "소켓", filters=SearchFilters(clusters=("sheets",)))
    assert ids(out) == [str(env["sheet"])]
    assert run(env, "소켓", filters=SearchFilters(saved_from=NOW + timedelta(days=1))).items == []


def test_metadata_path_finds_by_filename(env: Any) -> None:
    out = run(env, "제주여행")
    assert ids(out)[0] == str(env["trip"])
    assert "filename" in out.items[0]["match_reasons"]


def test_semantic_path_finds_paraphrase_and_debug_scores(env: Any) -> None:
    out = run(env, "서버가 여러 접속을 동시에 처리하는 방법", FakeEmbeddings(), debug=True)
    assert out.semantic_unavailable is False
    assert ids(out)[0] in (str(env["net"]), str(env["sheet"]))
    assert out.debug and all("score" in v for v in out.debug.values())
    down = run(env, "소켓", FakeEmbeddings(up=False))
    assert down.semantic_unavailable is True and down.items


def test_phrase_query_chains_bigrams_across_spacing() -> None:
    from dropmyinfo.adapters.outbound.postgres.search_engine import build_phrase_tsquery

    assert build_phrase_tsquery("소켓 서버") == "(소켓 <-> 켓서 <-> 서버)"
    assert build_phrase_tsquery("소켓서버") == build_phrase_tsquery("소켓 서버")
    assert build_phrase_tsquery("TCP 소켓 서버") == "(소켓 <-> 켓서 <-> 서버) & tcp"
    assert build_phrase_tsquery("소켓") is None  # bigram 하나면 AND와 같다
    assert build_phrase_tsquery("socket server") is None
