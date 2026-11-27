"""키워드 색인(PostgreSQL): 청크 저장·띄어쓰기 무시 검색·버전 전환·메타데이터 검색 필드 (Phase 19)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from dropmyinfo.adapters.outbound.postgres.content_repo import PgContentRepository
from dropmyinfo.adapters.outbound.postgres.job_store import sync_engine
from dropmyinfo.adapters.outbound.postgres.search_index import PgSearchIndex
from dropmyinfo.bootstrap.migrate import run_migrations
from dropmyinfo.domain.chunking import chunk_blocks
from dropmyinfo.domain.document import Block
from dropmyinfo.domain.search_text import query_terms

pytestmark = pytest.mark.component
NOW = datetime(2026, 11, 26, 12, tzinfo=UTC)


@pytest.fixture
def eng(pg_url: str) -> Any:
    run_migrations(pg_url)
    e = sync_engine(pg_url)
    with e.begin() as c:
        c.execute(
            text(
                "TRUNCATE analyses, settings, item_search_fields, chunks, content_blocks, user_annotations, item_tags, events, "
                "job_step_outputs, jobs, item_sources, item_versions, items, blobs CASCADE"
            )
        )
    return e


def make_item(
    e: Any, name: str = "과제 보고서.txt", path: str = "학교/네트워크/과제 보고서.txt"
) -> tuple[UUID, UUID]:
    item, version = uuid4(), uuid4()
    sha = uuid4().hex * 2
    with e.begin() as c:
        c.execute(
            text("INSERT INTO blobs (sha256,size_bytes,mime,storage_path) VALUES (:s,1,'text/plain','x')"),
            {"s": sha},
        )
        c.execute(
            text(
                "INSERT INTO items (id,item_kind,format_cluster,ext,system_title,processing_state,saved_at,updated_at)"
                " VALUES (:i,'file','notes','TXT','과제 보고서','STORED',:n,:n)"
            ),
            {"i": item, "n": NOW},
        )
        c.execute(
            text(
                "INSERT INTO item_versions (id,item_id,version_no,blob_sha256,original_name,relative_path,created_by,created_at)"
                " VALUES (:v,:i,1,:s,:name,:path,'system',:n)"
            ),
            {"v": version, "i": item, "s": sha, "n": NOW, "name": name, "path": path},
        )
        c.execute(text("UPDATE items SET current_version_id = :v WHERE id = :i"), {"v": version, "i": item})
    return item, version


def add_version(e: Any, item: UUID, no: int) -> UUID:
    v = uuid4()
    with e.begin() as c:
        sha = c.execute(
            text("SELECT blob_sha256 FROM item_versions WHERE item_id = :i LIMIT 1"), {"i": item}
        ).scalar()
        c.execute(
            text(
                "INSERT INTO item_versions (id,item_id,version_no,blob_sha256,original_name,created_by,created_at)"
                " VALUES (:v,:i,:no,:s,'과제 보고서.txt','user',:n)"
            ),
            {"v": v, "i": item, "no": no, "s": sha, "n": NOW},
        )
        c.execute(text("UPDATE items SET current_version_id = :v WHERE id = :i"), {"v": v, "i": item})
    return v


def hits(e: Any, query: str, table: str = "chunks") -> int:
    tsq = " & ".join(query_terms(query))
    cond = "AND is_current" if table == "chunks" else ""
    with e.connect() as c:
        return int(
            c.execute(
                text(f"SELECT count(*) FROM {table} WHERE tsv @@ to_tsquery('simple', :q) {cond}"), {"q": tsq}
            ).scalar()
        )


def index(e: Any, item: UUID, version: UUID, texts: list[str]) -> int:
    content = PgContentRepository(e)
    blocks = [
        Block("paragraph", t, {"type": "text_lines", "start": i + 1, "end": i + 1})
        for i, t in enumerate(texts)
    ]
    content.replace_blocks(item, version, "normalize@1", blocks, "요약", False, NOW)
    return PgSearchIndex(e).replace_chunks(item, version, chunk_blocks(content.load_blocks(version)), NOW)


def test_keyword_search_ignores_spacing_and_maps_back_to_blocks(eng: Any) -> None:
    item, v1 = make_item(eng)
    assert index(eng, item, v1, ["네트워크프로그래밍 과제는 소켓 서버 구현", "TCP 연결 12월 3일 마감"]) == 1
    assert hits(eng, "네트워크 프로그래밍") == 1
    assert hits(eng, "네트워크프로그래밍") == 1
    assert hits(eng, "tcp 마감") == 1
    assert hits(eng, "없는단어") == 0
    with eng.connect() as c:
        row = c.execute(text("SELECT block_ids, location FROM chunks")).one()
        n_blocks = c.execute(
            text("SELECT count(*) FROM content_blocks WHERE id = ANY(:b)"), {"b": row.block_ids}
        ).scalar()
    assert n_blocks == 2
    assert row.location == {"type": "text_lines", "start": 1, "end": 2}

    # 재색인은 멱등 (같은 버전 청크를 바꿔 쓴다)
    index(eng, item, v1, ["네트워크프로그래밍 과제는 소켓 서버 구현"])
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM chunks")).scalar() == 1


def test_new_version_replaces_old_chunks_in_search(eng: Any) -> None:
    item, v1 = make_item(eng)
    index(eng, item, v1, ["옛본문 단어"])
    v2 = add_version(eng, item, 2)
    index(eng, item, v2, ["새본문 단어"])
    assert hits(eng, "옛본문") == 0
    assert hits(eng, "새본문") == 1
    with eng.connect() as c:
        assert (
            c.execute(text("SELECT count(*) FROM chunks WHERE version_id = :v"), {"v": v1}).scalar() == 1
        )  # 보존


def test_item_search_fields_cover_title_filename_path_tags_notes(eng: Any) -> None:
    item, v1 = make_item(eng)
    with eng.begin() as c:
        c.execute(text("INSERT INTO tags (id, name) VALUES (gen_random_uuid(), '중간고사')"))
        c.execute(
            text("INSERT INTO item_tags (item_id, tag_id, origin) SELECT :i, id, 'user' FROM tags"),
            {"i": item},
        )
        c.execute(
            text(
                "INSERT INTO user_annotations (item_id, body, updated_at) VALUES (:i, '교수님 피드백 반영', :n)"
            ),
            {"i": item, "n": NOW},
        )
    index(eng, item, v1, [])  # 본문 없는 자료도 메타데이터로 검색된다
    for q in ("과제보고서", "네트워크", "중간고사", "피드백"):
        assert hits(eng, q, "item_search_fields") == 1, q
    with eng.connect() as c:
        r = c.execute(text("SELECT title_norm, path_norm FROM item_search_fields")).one()
    assert r.title_norm == "과제 보고서" and r.path_norm == "학교/네트워크/과제 보고서.txt"


def test_embeddings_saved_per_model_version_and_nearest_neighbor(eng: Any) -> None:
    from dropmyinfo.adapters.outbound.postgres.search_index import PgEmbeddingStore

    item, v1 = make_item(eng)
    index(eng, item, v1, ["소켓 서버 구현"])
    store = PgEmbeddingStore(eng)
    pending = store.pending_chunks(v1, "e5@1")
    assert len(pending) == 1
    assert pending[0][1].startswith("passage: 과제 보고서")
    vec = [0.0] * 768
    vec[0] = 1.0
    store.save("e5@1", [(pending[0][0], vec)])
    assert store.pending_chunks(v1, "e5@1") == []
    assert len(store.pending_chunks(v1, "e5@2")) == 1  # 모델이 바뀌면 다시 만든다
    with eng.connect() as c:
        q = "[" + ",".join(["1"] + ["0"] * 767) + "]"
        nearest = c.execute(
            text(
                "SELECT chunk_id, 1 - (embedding <=> CAST(:q AS vector)) AS sim FROM chunk_embeddings "
                "WHERE model_version = 'e5@1' ORDER BY embedding <=> CAST(:q AS vector) LIMIT 1"
            ),
            {"q": q},
        ).one()
    assert nearest.chunk_id == pending[0][0] and nearest.sim > 0.99


def test_analysis_save_keeps_user_title_and_tags(eng: Any) -> None:
    """AC-06·FR-AI-006: AI 재분석은 사용자 제목·사용자 태그를 덮어쓰지 않는다."""
    from dropmyinfo.adapters.outbound.postgres.analysis_store import PgAnalysisStore, create_analysis_job_sync
    from dropmyinfo.domain.analysis import clean_result

    item, v1 = make_item(eng)
    index(eng, item, v1, ["소켓 서버 구현 과제"])
    with eng.begin() as c:
        c.execute(
            text("UPDATE items SET user_title = '내가 정한 제목', processing_state = 'READY' WHERE id = :i"),
            {"i": item},
        )
        c.execute(text("INSERT INTO tags (id, name) VALUES (gen_random_uuid(), '내태그')"))
        c.execute(
            text(
                "INSERT INTO item_tags (item_id, tag_id, origin) SELECT :i, id, 'user' FROM tags WHERE name='내태그'"
            ),
            {"i": item},
        )
        c.execute(
            text(
                "INSERT INTO settings (key, value, updated_at) VALUES ('ai.background_analysis', 'true', now()) ON CONFLICT (key) DO UPDATE SET value='true'"
            )
        )
        job_id = create_analysis_job_sync(c, item, "reanalysis", True, NOW)
        assert create_analysis_job_sync(c, item, "reanalysis", True, NOW) is None  # 중복 대기 방지
    store = PgAnalysisStore(eng)
    job = store.claim(job_id, NOW)
    assert job is not None and job.chunks
    raw = {
        "title": "AI 제목",
        "summary_short": "s",
        "summary_long": "l",
        "item_type": "과제",
        "domain": "학교",
        "topics": ["소켓", "TCP"],
        "entities": [],
    }
    store.save(job, clean_result(raw, {}), "gpt", NOW)
    with eng.connect() as c:
        r = c.execute(
            text(
                "SELECT display_title, ai_title, ai_state, processing_state, domain_label FROM items WHERE id = :i"
            ),
            {"i": item},
        ).one()
        tags = {
            (t.name, t.origin)
            for t in c.execute(
                text(
                    "SELECT t.name, it.origin FROM item_tags it JOIN tags t ON t.id = it.tag_id WHERE it.item_id = :i"
                ),
                {"i": item},
            )
        }
        kinds = {k for (k,) in c.execute(text("SELECT kind FROM analyses WHERE item_id = :i"), {"i": item})}
    assert r.display_title == "내가 정한 제목" and r.ai_title == "AI 제목"
    assert (r.ai_state, r.processing_state, r.domain_label) == ("AI_READY", "READY", "학교")
    assert tags == {("내태그", "user"), ("소켓", "ai"), ("TCP", "ai")}
    assert kinds == {"title", "summary_short", "summary_long", "classification", "entities"}
    # 자동 분석이 꺼져 있으면 처리 후 예약하지 않는다
    with eng.begin() as c:
        c.execute(text("UPDATE settings SET value = 'false' WHERE key = 'ai.background_analysis'"))
    assert store.schedule_after_ingest(item, NOW) is None


def test_trashed_item_chunks_leave_the_index_and_return_on_restore(eng: Any, pg_url: str) -> None:
    """Phase 48: 삭제함 자료의 청크는 검색 색인 밖(is_current=false), 복원하면 현재 버전 청크만 돌아온다."""
    import asyncio

    from dropmyinfo.adapters.outbound.postgres.db import make_engine
    from dropmyinfo.adapters.outbound.postgres.item_edits import PgItemEditRepository

    item, v1 = make_item(eng)
    index(eng, item, v1, ["첫판단어 휴지통 시험 본문"])
    v2 = add_version(eng, item, 2)
    index(eng, item, v2, ["둘째판단어 휴지통 시험 본문"])
    assert hits(eng, "둘째판단어") == 1 and hits(eng, "첫판단어") == 0

    async def flip(deleted: bool) -> None:
        ae = make_engine(pg_url)
        try:
            assert await PgItemEditRepository(ae).set_deleted(item, deleted, NOW) is True
        finally:
            await ae.dispose()

    asyncio.run(flip(True))
    assert hits(eng, "둘째판단어") == 0  # 삭제함 → 색인에서 빠짐
    # 처리 중에 삭제함으로 간 자료를 다시 색인해도 색인에 들어가지 않는다
    index(eng, item, v2, ["둘째판단어 휴지통 시험 본문 다시"])
    assert hits(eng, "둘째판단어") == 0
    asyncio.run(flip(False))
    assert hits(eng, "둘째판단어") == 1 and hits(eng, "첫판단어") == 0  # 현재 버전만 복원
