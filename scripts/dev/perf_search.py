"""검색 성능 측정 (Phase 24, NFR-PERF-002·003).

운영 DB와 분리된 테스트 DB(dmi_perf)에 합성 청크 10만 개(자료 1만 개 × 10청크, 768차원 임베딩 포함)를 만들고
키워드 검색과 혼합 검색의 p50·p95를 잰다. api 컨테이너 안에서 실행한다(앱 코드·DB 드라이버 재사용):

  docker exec -i dropmyinfo-api-1 python - --chunks 100000 < scripts/dev/perf_search.py

목표: 키워드 p95 ≤ 800ms, 혼합 p95 ≤ 2초. 같은 시드로 다시 만들면 같은 데이터가 나온다(반복 가능).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import text

from dropmyinfo.adapters.outbound.postgres.db import make_engine
from dropmyinfo.adapters.outbound.postgres.search_engine import SearchEngine
from dropmyinfo.application.ports.embedding import Embeddings
from dropmyinfo.bootstrap.migrate import run_migrations
from dropmyinfo.bootstrap.settings import get_settings
from dropmyinfo.domain.search_text import compact, normalize, search_field_values, token_string

PERF_DB = "dmi_perf"
MODEL = "perf@1"
# 대량 적재 동안에는 검색 인덱스를 빼 두고, 다 넣은 뒤 한 번에 만든다 (행마다 HNSW 갱신은 매우 느리다)
INDEXES = {
    "chunks_tsv_gin": "CREATE INDEX chunks_tsv_gin ON chunks USING GIN (tsv) WHERE is_current",
    "chunks_trgm_gin": "CREATE INDEX chunks_trgm_gin ON chunks USING GIN (text_norm gin_trgm_ops) WHERE is_current",
    "chunk_emb_hnsw": "CREATE INDEX chunk_emb_hnsw ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) WITH (m = 32, ef_construction = 200)",
}
LOC = '{"type": "text_lines", "start": 1, "end": 1}'
NOW = datetime(2026, 11, 26, tzinfo=UTC)
WORDS = (
    "네트워크 프로그래밍 소켓 서버 클라이언트 운영체제 교착 상태 스레드 프로세스 데이터베이스 인덱스 쿼리 트랜잭션 "
    "회의록 결정 사항 일정 마감 과제 보고서 발표 자료 예산 지출 수입 계약 보증금 여행 숙소 항공권 레시피 재료 "
    "운동 루틴 독서 기록 영어 표현 면접 자기소개서 장학금 성적 증명서 이사 준비 노트북 사양 기후 변화 도시 "
    "marketing socket server thread index query budget report schedule deadline travel recipe"
).split()
QUERIES = [
    "소켓 서버", "네트워크 프로그래밍", "교착 상태", "데이터베이스 인덱스", "회의록 결정", "과제 마감",
    "예산 지출", "여행 숙소", "운동 루틴", "장학금 성적", "노트북 사양", "기후 변화 도시", "socket server",
    "면접 자기소개서", "이사 준비", "레시피 재료", "트랜잭션 쿼리", "발표 자료", "보증금 계약", "영어 표현",
]  # fmt: skip


def perf_url() -> str:
    url = get_settings().sqlalchemy_url()
    return url.rsplit("/", 1)[0] + f"/{PERF_DB}"


def sentence(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(n)) + "."


def vec(rng: random.Random) -> str:
    v = [rng.gauss(0, 1) for _ in range(768)]
    norm = sum(x * x for x in v) ** 0.5
    return "[" + ",".join(f"{x / norm:.5f}" for x in v) + "]"


async def ensure_db() -> None:
    admin = make_engine(get_settings().sqlalchemy_url())
    async with admin.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        exists = (await conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :d"), {"d": PERF_DB})).first()
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{PERF_DB}"'))
            await conn.execute(text(f'GRANT ALL ON DATABASE "{PERF_DB}" TO CURRENT_USER'))
    await admin.dispose()
    await asyncio.to_thread(run_migrations, perf_url())


async def generate(total_chunks: int, per_item: int = 10, seed: int = 7) -> None:
    engine = make_engine(perf_url())
    rng = random.Random(seed)
    async with engine.begin() as conn:
        have = (await conn.execute(text("SELECT count(*) FROM chunks"))).scalar() or 0
        if have >= total_chunks:
            print(json.dumps({"generate": "skip", "chunks": have}))
            await engine.dispose()
            await build_indexes()
            return
        for name in INDEXES:
            await conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
        await conn.execute(
            text(
                "TRUNCATE chunk_embeddings, item_search_fields, chunks, content_blocks, item_versions, items, blobs CASCADE"
            )
        )
    t0 = time.perf_counter()
    items = total_chunks // per_item
    batch = 200
    for start in range(0, items, batch):
        rows_items, rows_versions, rows_chunks, rows_fields, rows_emb, rows_blobs = [], [], [], [], [], []
        for _ in range(start, min(items, start + batch)):
            iid, vid = uuid.uuid4(), uuid.uuid4()
            sha = uuid.uuid4().hex * 2
            title = sentence(rng, 3).rstrip(".")
            saved = NOW - timedelta(days=rng.randint(0, 900))
            rows_blobs.append({"s": sha})
            rows_items.append({"i": iid, "t": title, "v": vid, "n": saved})
            rows_versions.append({"v": vid, "i": iid, "s": sha, "name": f"{title}.txt", "n": saved})
            f = search_field_values(title, f"{title}.txt", f"자료/{title}.txt", [], "")
            rows_fields.append({"id": iid, **f})
            for o in range(per_item):
                cid = uuid.uuid4()
                body = " ".join(sentence(rng, rng.randint(8, 20)) for _ in range(4))
                rows_chunks.append(
                    {"id": cid, "item": iid, "v": vid, "o": o, "text": body, "norm": normalize(body), "loc": LOC,
                     "compact": compact(body), "tokens": token_string(body)}
                )  # fmt: skip
                rows_emb.append({"c": cid, "e": vec(rng)})
        async with engine.begin() as conn:
            await conn.execute(text("INSERT INTO blobs (sha256,size_bytes,mime,storage_path) VALUES (:s,1,'text/plain','x')"), rows_blobs)
            await conn.execute(
                text(
                    "INSERT INTO items (id,item_kind,format_cluster,ext,system_title,processing_state,saved_at,updated_at) "
                    "VALUES (:i,'file','notes','TXT',:t,'READY',:n,:n)"
                ),
                rows_items,
            )
            await conn.execute(
                text(
                    "INSERT INTO item_versions (id,item_id,version_no,blob_sha256,original_name,relative_path,created_by,created_at) "
                    "VALUES (:v,:i,1,:s,:name,:name,'system',:n)"
                ),
                rows_versions,
            )
            await conn.execute(text("UPDATE items SET current_version_id = v.id FROM item_versions v WHERE v.item_id = items.id AND items.current_version_id IS NULL"))
            await conn.execute(
                text(
                    "INSERT INTO chunks (id,item_id,version_id,block_ids,location,ordinal,heading_path,text,text_norm,text_compact,tsv,is_current) "
                    "VALUES (:id,:item,:v,'{}',CAST(:loc AS jsonb),:o,'',:text,:norm,:compact,"
                    "to_tsvector('simple', :tokens),true)"
                ),
                rows_chunks,
            )
            await conn.execute(
                text(
                    "INSERT INTO item_search_fields (item_id,title_norm,filename_norm,path_norm,tags_norm,notes_norm,tsv) "
                    "VALUES (:id,:title_norm,:filename_norm,:path_norm,:tags_norm,:notes_norm,"
                    "setweight(to_tsvector('simple', :tok_a),'A') || setweight(to_tsvector('simple', :tok_b),'B') || "
                    "setweight(to_tsvector('simple', :tok_c),'C'))"
                ),
                rows_fields,
            )
            await conn.execute(
                text(f"INSERT INTO chunk_embeddings (chunk_id, model_version, embedding) VALUES (:c, '{MODEL}', CAST(:e AS vector))"),
                rows_emb,
            )
        if (start // batch) % 10 == 0:
            print(json.dumps({"items": start + batch, "elapsed_s": round(time.perf_counter() - t0)}), flush=True)
    print(json.dumps({"generate": "done", "chunks": items * per_item, "seconds": round(time.perf_counter() - t0)}))
    await engine.dispose()
    await build_indexes()


async def build_indexes() -> None:
    engine = make_engine(perf_url())
    t0 = time.perf_counter()
    async with engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        # HNSW(10만×768차원)는 약 400MB가 메모리에 들어가야 빠르다. 컨테이너 상한 1GB 안에서 640MB, 공유 메모리가 작아 병렬 생성은 끈다
        await conn.execute(text("SET maintenance_work_mem = '1GB'"))
        await conn.execute(text("SET max_parallel_maintenance_workers = 0"))
        for name, ddl in INDEXES.items():
            exists = (await conn.execute(text("SELECT 1 FROM pg_indexes WHERE indexname = :n"), {"n": name})).first()
            if not exists:
                await conn.execute(text(ddl))
        await conn.execute(text("ANALYZE"))
    print(json.dumps({"indexes": "ready", "seconds": round(time.perf_counter() - t0)}), flush=True)
    await engine.dispose()


class RandomEmbeddings:
    """질의 임베딩: 모델 서비스 대신 고정 시드 무작위 벡터 (DB 쪽 HNSW 비용만 측정)."""

    def __init__(self) -> None:
        self.rng = random.Random(11)
        self.delay = 0.0

    def model_version(self) -> str:
        return MODEL

    def embed(self, texts: list[str], kind: Literal["passage", "query"] = "passage") -> Embeddings:
        v = json.loads(vec(self.rng))
        return Embeddings(MODEL, 768, [v for _ in texts])


async def measure(rounds: int) -> dict[str, object]:
    engine = make_engine(perf_url())
    out: dict[str, object] = {}
    try:
        for label, emb in (("keyword", None), ("hybrid", RandomEmbeddings())):
            se = SearchEngine(engine, emb, lambda: NOW)
            await se.search("워밍업")
            times = []
            for r in range(rounds):
                q = QUERIES[r % len(QUERIES)]
                t = time.perf_counter()
                res = await se.search(q, limit=20)
                times.append((time.perf_counter() - t) * 1000)
                assert res.items or label == "keyword"
            times.sort()
            out[label] = {
                "p50_ms": round(statistics.median(times)),
                "p95_ms": round(times[int(len(times) * 0.95) - 1]),
                "max_ms": round(times[-1]),
                "n": len(times),
            }
    finally:
        await engine.dispose()
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", type=int, default=100_000)
    ap.add_argument("--rounds", type=int, default=60)
    args = ap.parse_args()
    await ensure_db()
    await generate(args.chunks)
    print(json.dumps(await measure(args.rounds), ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
