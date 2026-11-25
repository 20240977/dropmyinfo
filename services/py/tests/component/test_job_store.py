"""작업 저장소(PostgreSQL): 중복 점유 방지, 상태·이벤트 기록, 멈춘 작업 탐지 (NFR-REL-002)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from dropmyinfo.adapters.inbound.http.routes.events import fetch_after
from dropmyinfo.adapters.outbound.postgres.db import make_engine
from dropmyinfo.adapters.outbound.postgres.job_store import PgJobStore, sync_engine
from dropmyinfo.bootstrap.migrate import run_migrations

pytestmark = pytest.mark.component
NOW = datetime(2026, 11, 26, 12, tzinfo=UTC)


@pytest.fixture
def store(pg_url: str) -> tuple[PgJobStore, Any]:
    run_migrations(pg_url)
    eng = sync_engine(pg_url)
    with eng.begin() as c:
        c.execute(
            text("TRUNCATE events, job_step_outputs, jobs, item_sources, item_versions, items, blobs CASCADE")
        )
    return PgJobStore(eng), eng


def make_job(eng: Any, created: datetime = NOW, state: str = "queued") -> UUID:
    item, version, job = uuid4(), uuid4(), uuid4()
    sha = uuid4().hex * 2
    with eng.begin() as c:
        c.execute(
            text("INSERT INTO blobs (sha256,size_bytes,mime,storage_path) VALUES (:s,1,'text/plain','x')"),
            {"s": sha},
        )
        c.execute(
            text(
                "INSERT INTO items (id,item_kind,format_cluster,ext,system_title,processing_state,saved_at,updated_at)"
                " VALUES (:i,'file','notes','TXT','a','STORED',:n,:n)"
            ),
            {"i": item, "n": created},
        )
        c.execute(
            text(
                "INSERT INTO item_versions (id,item_id,version_no,blob_sha256,original_name,created_by,created_at)"
                " VALUES (:v,:i,1,:s,'a.txt','system',:n)"
            ),
            {"v": version, "i": item, "s": sha, "n": created},
        )
        c.execute(text("UPDATE items SET current_version_id = :v WHERE id = :i"), {"v": version, "i": item})
        c.execute(
            text(
                "INSERT INTO jobs (id,item_id,version_id,kind,state,current_step,created_at)"
                " VALUES (:j,:i,:v,'ingest',:st,'extract',:n)"
            ),
            {"j": job, "i": item, "v": version, "st": state, "n": created},
        )
    return job


def test_claim_is_exclusive_under_concurrency(store: tuple[PgJobStore, Any]) -> None:
    s, eng = store
    job = make_job(eng)
    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(lambda _: s.claim(job, NOW, NOW - timedelta(minutes=5)), range(8)))
    assert sum(r is not None for r in results) == 1
    info = next(r for r in results if r)
    assert info.mime == "text/plain" and info.original_name == "a.txt"


def test_move_finish_fail_update_item_and_events(store: tuple[PgJobStore, Any]) -> None:
    s, eng = store
    job = make_job(eng)
    info = s.claim(job, NOW, NOW - timedelta(minutes=5))
    assert info
    s.move(info, step="extract", processing_state="EXTRACTING", now=NOW)
    s.fail(
        info,
        step="ocr",
        processing_state="RETRYABLE_FAILED",
        code="OCR_FAILED",
        user_message="x",
        retryable=True,
        now=NOW,
    )
    with eng.connect() as c:
        row = c.execute(text("SELECT state, failed_step, error_code FROM jobs")).one()
        assert tuple(row) == ("failed", "ocr", "OCR_FAILED")
        assert c.execute(text("SELECT processing_state FROM items")).scalar() == "RETRYABLE_FAILED"
        assert c.execute(text("SELECT count(*) FROM events")).scalar() == 3
    s.requeue(job)
    assert s.claim(job, NOW, NOW - timedelta(minutes=5)) is not None


def test_stale_running_and_lost_queued_jobs_are_found_once(store: tuple[PgJobStore, Any]) -> None:
    s, eng = store
    lost = make_job(eng, created=NOW - timedelta(minutes=10))
    fresh = make_job(eng, created=NOW)
    running = make_job(eng, created=NOW - timedelta(minutes=30))
    s.claim(running, NOW - timedelta(minutes=20), NOW - timedelta(minutes=25))
    found = {j for j, _ in s.stale_jobs(NOW, NOW - timedelta(minutes=5), NOW - timedelta(minutes=2))}
    assert found == {lost, running}
    assert fresh not in found
    # 방금 다시 넣은 queued 작업은 1분 안에 또 넣지 않는다
    again = {j for j, _ in s.stale_jobs(NOW, NOW - timedelta(minutes=5), NOW - timedelta(minutes=2))}
    assert lost not in again


def test_step_outputs_are_recorded_once(store: tuple[PgJobStore, Any]) -> None:
    s, _eng = store
    v = uuid4()
    s.record_step(v, "extract", "pdf@1", {"blocks": 1}, NOW)
    s.record_step(v, "extract", "pdf@1", {"blocks": 99}, NOW)
    assert s.step_done(v, "extract", "pdf@1") == {"blocks": 1}
    assert s.step_done(v, "extract", "pdf@2") is None


def test_sse_fetch_after_returns_events_in_order(store: tuple[PgJobStore, Any], pg_url: str) -> None:
    s, eng = store
    job = make_job(eng)
    info = s.claim(job, NOW, NOW - timedelta(minutes=5))
    assert info
    s.move(info, step="extract", processing_state="EXTRACTING", now=NOW)

    async def read() -> list[dict[str, Any]]:
        engine = make_engine(pg_url)
        try:
            return await fetch_after(engine, 0)
        finally:
            await engine.dispose()

    events = asyncio.run(read())
    assert [e["type"] for e in events] == ["job.updated", "job.updated"]
    assert events[0]["seq"] < events[1]["seq"]
    assert events[1]["payload"]["processing_state"] == "EXTRACTING"
