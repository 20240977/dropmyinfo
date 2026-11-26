"""업로드 API 전체 흐름: 실제 PostgreSQL + 로컬 원본 저장소 (Phase 7, FR-ING-008·009·010)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from dropmyinfo.adapters.inbound.http.app import create_app
from dropmyinfo.adapters.inbound.http.context import AppContext
from dropmyinfo.adapters.inbound.http.routes import ingest
from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.adapters.outbound.filetype import MagicFileTypeDetector
from dropmyinfo.adapters.outbound.postgres.db import make_engine
from dropmyinfo.adapters.outbound.postgres.ingest_repo import PgIngestRepository
from dropmyinfo.adapters.outbound.redis.job_queue import RecordingJobQueue
from dropmyinfo.application.capture_service import CaptureService
from dropmyinfo.application.gate_service import GateService, GateSnapshot
from dropmyinfo.application.upload_service import UploadService
from dropmyinfo.bootstrap.migrate import run_migrations
from dropmyinfo.domain.gate import GateAction, GateDecision, GateState

pytestmark = pytest.mark.component
HOST = "127.0.0.1:17831"
H = {"origin": f"http://{HOST}", "x-dmi-csrf": "t"}
NOW = datetime(2026, 11, 25, tzinfo=UTC)


class Env:
    def __init__(self, client: httpx.AsyncClient, queue: RecordingJobQueue, engine: Any, data: Path) -> None:
        self.client = client
        self.queue = queue
        self.engine = engine
        self.data = data

    async def scalar(self, sql: str, **kw: Any) -> Any:
        async with self.engine.connect() as conn:
            return (await conn.execute(text(sql), kw)).scalar()


@pytest.fixture
async def env(pg_url: str, tmp_path: Path) -> AsyncIterator[Env]:
    await asyncio.to_thread(run_migrations, pg_url)
    engine = make_engine(pg_url)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE events, jobs, item_tags, item_sources, item_versions, items, blobs, uploads, sources CASCADE"
            )
        )
    queue = RecordingJobQueue()
    repo = PgIngestRepository(engine)
    uploads = UploadService(
        repo,
        FileSystemBlobStore(tmp_path),
        queue,
        MagicFileTypeDetector(),
        tmp_path / "uploads",
        max_file_bytes=1024 * 1024,
        clock=lambda: NOW,
    )
    gate = GateService(tmp_path / "config", tmp_path / "originals", repo)  # type: ignore[arg-type]
    ctx = AppContext(
        gate=gate,
        allowed_hosts=(HOST,),
        allowed_origins=(f"http://{HOST}",),
        clock=lambda: NOW,
        services={
            "uploads": uploads,
            "ingest_repo": repo,
            "capture": CaptureService(repo, FileSystemBlobStore(tmp_path), queue, lambda: NOW),
        },
    )
    app = create_app(ctx, extra_routers=(ingest.router,))
    ctx.gate_snapshot = GateSnapshot(GateDecision(GateState.READY, GateAction.NONE), "x")
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=f"http://{HOST}", cookies={"dmi_csrf": "t"}
    )
    async with client:
        yield Env(client, queue, engine, tmp_path)
    await engine.dispose()


async def upload(env: Env, data: bytes, name: str, *, part: int = 1024, **extra: Any) -> httpx.Response:
    sha = extra.pop("sha", hashlib.sha256(data).hexdigest())
    r = await env.client.post(
        "/api/v1/uploads",
        json={"sha256": sha, "size": len(data), "filename": name, "part_size": part, **extra},
        headers=H,
    )
    assert r.status_code == 201, r.text
    up = r.json()
    # 순서를 섞어 보낸다
    for n in reversed(range(up["total_parts"])):
        chunk = data[n * part : (n + 1) * part]
        pr = await env.client.put(f"/api/v1/uploads/{up['upload_id']}/parts/{n}", content=chunk, headers=H)
        assert pr.status_code == 200, pr.text
    return await env.client.post(f"/api/v1/uploads/{up['upload_id']}/complete", headers=H)


async def test_upload_creates_item_version_job_and_blob(env: Env) -> None:
    data = ("# 네트워크 과제\n소켓 서버 구현\n" * 200).encode()
    src = (await env.client.post("/api/v1/sources", json={"display_name": "과제"}, headers=H)).json()
    r = await upload(env, data, "week12.md", relative_path="과제/week12.md", source_id=src["id"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["duplicate"] is False
    assert await env.scalar("SELECT processing_state FROM items WHERE id = :i", i=body["item_id"]) == "STORED"
    assert await env.scalar("SELECT ext FROM items") == "MD"
    assert await env.scalar("SELECT item_kind FROM items") == "markdown"
    assert await env.scalar("SELECT mime FROM blobs") == "text/markdown"
    assert await env.scalar("SELECT state FROM jobs") == "queued"
    assert await env.scalar("SELECT count(*) FROM events") == 2
    assert len(env.queue.items) == 1
    sha = hashlib.sha256(data).hexdigest()
    assert (env.data / "originals" / sha[:2] / sha[2:4] / sha).read_bytes() == data
    assert not (env.data / "uploads" / r.json()["item_id"]).exists()

    m = await env.client.post(
        "/api/v1/ingest/manifests",
        json={
            "source_id": src["id"],
            "files": [
                {
                    "relative_path": "과제/week12.md",
                    "filename": "week12.md",
                    "size": len(data),
                    "sha256": sha,
                },
                {
                    "relative_path": "다른/복사본.md",
                    "filename": "복사본.md",
                    "size": len(data),
                    "sha256": sha,
                },
                {"relative_path": "새.txt", "filename": "새.txt", "size": 3, "sha256": "a" * 64},
                {
                    "relative_path": "큰.bin",
                    "filename": "큰.bin",
                    "size": 5 * 1024 * 1024,
                    "sha256": "b" * 64,
                },
            ],
        },
        headers=H,
    )
    results = [x["result"] for x in m.json()["results"]]
    assert results == ["duplicate_same_source", "duplicate_same_source", "new", "too_large"]


async def test_complete_is_idempotent(env: Env) -> None:
    data = b"hello"
    sha = hashlib.sha256(data).hexdigest()
    up = (
        await env.client.post(
            "/api/v1/uploads",
            json={"sha256": sha, "size": 5, "filename": "a.txt", "part_size": 1024},
            headers=H,
        )
    ).json()
    await env.client.put(f"/api/v1/uploads/{up['upload_id']}/parts/0", content=data, headers=H)
    first = (await env.client.post(f"/api/v1/uploads/{up['upload_id']}/complete", headers=H)).json()
    again = (await env.client.post(f"/api/v1/uploads/{up['upload_id']}/complete", headers=H)).json()
    assert first == again
    assert await env.scalar("SELECT count(*) FROM items") == 1


async def test_hash_mismatch_creates_nothing(env: Env) -> None:
    r = await upload(env, b"real content", "a.txt", sha="c" * 64)
    assert r.status_code == 422
    assert r.json()["code"] == "UPLOAD_HASH_MISMATCH"
    assert await env.scalar("SELECT count(*) FROM items") == 0
    assert not any(p.is_file() for p in (env.data / "originals").rglob("*") if ".tmp" not in p.parts)


async def test_too_large_and_incomplete(env: Env) -> None:
    r = await env.client.post(
        "/api/v1/uploads",
        json={"sha256": "a" * 64, "size": 2 * 1024 * 1024, "filename": "big.bin"},
        headers=H,
    )
    assert r.status_code == 413
    assert r.json()["code"] == "UPLOAD_TOO_LARGE"
    up = (
        await env.client.post(
            "/api/v1/uploads",
            json={"sha256": "a" * 64, "size": 3000, "filename": "x.bin", "part_size": 1024},
            headers=H,
        )
    ).json()
    r = await env.client.post(f"/api/v1/uploads/{up['upload_id']}/complete", headers=H)
    assert r.status_code == 409
    assert r.json()["code"] == "UPLOAD_INCOMPLETE"
    status = (await env.client.get(f"/api/v1/uploads/{up['upload_id']}")).json()
    assert status["received_parts"] == [] and status["total_parts"] == 3


async def test_duplicate_policies(env: Env) -> None:
    data = b"same bytes"
    first = (await upload(env, data, "a.txt")).json()
    again = (await upload(env, data, "b.txt")).json()
    assert again == {"item_id": first["item_id"], "job_id": None, "duplicate": True}
    separate = (await upload(env, data, "c.txt", duplicate_policy="new_item")).json()
    assert separate["item_id"] != first["item_id"] and separate["duplicate"] is False
    assert await env.scalar("SELECT count(*) FROM items") == 2
    assert await env.scalar("SELECT count(*) FROM blobs") == 1


async def test_docx_mime_and_sanitized_names(env: Env) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    data = buf.getvalue()
    r = await upload(env, data, '../../보고서:"최종".docx', relative_path="../../etc/보고서.docx")
    assert r.status_code == 200
    assert (await env.scalar("SELECT mime FROM blobs")).endswith("wordprocessingml.document")
    assert await env.scalar("SELECT original_name FROM item_versions") == "보고서최종.docx"
    assert await env.scalar("SELECT relative_path FROM item_versions") == "etc/보고서.docx"


async def test_zero_byte_file(env: Env) -> None:
    r = await upload(env, b"", "empty.txt")
    assert r.status_code == 200
    assert await env.scalar("SELECT size_bytes FROM blobs") == 0


async def test_link_existing_adds_source_without_upload(env: Env) -> None:
    data = b"shared content"
    first = (await upload(env, data, "a.txt")).json()
    src = (await env.client.post("/api/v1/sources", json={"display_name": "두번째 폴더"}, headers=H)).json()
    sha = hashlib.sha256(data).hexdigest()
    r = await env.client.post(
        "/api/v1/ingest/links",
        json={
            "source_id": src["id"],
            "files": [
                {"relative_path": "sub/a.txt", "sha256": sha},
                {"relative_path": "x.txt", "sha256": "d" * 64},
            ],
        },
        headers=H,
    )
    assert r.json() == {"linked": 1}
    assert (
        await env.scalar("SELECT relative_path FROM item_sources WHERE item_id = :i", i=first["item_id"])
        == "sub/a.txt"
    )


async def test_rescan_marks_missing_paths(env: Env) -> None:
    src = (await env.client.post("/api/v1/sources", json={"display_name": "폴더"}, headers=H)).json()
    await upload(env, b"one", "a.txt", relative_path="a.txt", source_id=src["id"])
    await upload(env, b"two", "b.txt", relative_path="b.txt", source_id=src["id"])
    r = await env.client.post(
        f"/api/v1/sources/{src['id']}/seen", json={"relative_paths": ["a.txt"]}, headers=H
    )
    assert r.json() == {"missing": 1}
    assert await env.scalar("SELECT count(*) FROM item_sources WHERE missing_at IS NOT NULL") == 1
    assert await env.scalar("SELECT count(*) FROM items") == 2
    r = await env.client.post(
        f"/api/v1/sources/{src['id']}/seen", json={"relative_paths": ["a.txt", "b.txt"]}, headers=H
    )
    assert r.json() == {"missing": 0}
    assert await env.scalar("SELECT count(*) FROM item_sources WHERE missing_at IS NOT NULL") == 0


async def test_note_without_title_uses_first_line_and_keeps_tags(env: Env) -> None:
    r = await env.client.post(
        "/api/v1/ingest/text",
        json={
            "title": "",
            "body": "\n## 팀 프로젝트 아이디어\n자세한 내용",
            "tags": ["아이디어", " 회의 ", "아이디어"],
        },
        headers=H,
    )
    assert r.status_code == 201, r.text
    iid = r.json()["item_id"]
    assert await env.scalar("SELECT display_title FROM items WHERE id = :i", i=iid) == "팀 프로젝트 아이디어"
    assert await env.scalar("SELECT user_title FROM items WHERE id = :i", i=iid) is None
    assert await env.scalar("SELECT item_kind FROM items WHERE id = :i", i=iid) == "note"
    tags = await env.scalar("SELECT array_agg(t.name) FROM item_tags it JOIN tags t ON t.id = it.tag_id")
    assert sorted(tags) == sorted(["아이디어", "회의"])
    assert len(env.queue.items) == 1


async def test_note_with_title_is_user_confirmed_and_empty_body_rejected(env: Env) -> None:
    r = await env.client.post("/api/v1/ingest/text", json={"title": "내 제목", "body": "본문"}, headers=H)
    assert (
        await env.scalar("SELECT display_title FROM items WHERE id = :i", i=r.json()["item_id"]) == "내 제목"
    )
    r = await env.client.post("/api/v1/ingest/text", json={"body": "   "}, headers=H)
    assert r.status_code == 422 and r.json()["code"] == "NOTE_EMPTY"


async def test_url_saved_once_and_rejects_non_http(env: Env) -> None:
    r = await env.client.post("/api/v1/ingest/url", json={"url": "https://WWW.Example.com/a?b=1"}, headers=H)
    assert r.status_code == 201 and r.json()["duplicate"] is False
    assert await env.scalar("SELECT display_title FROM items") == "example.com"
    again = await env.client.post(
        "/api/v1/ingest/url", json={"url": "https://www.example.com/a?b=1"}, headers=H
    )
    assert again.json()["duplicate"] is True
    assert await env.scalar("SELECT count(*) FROM items") == 1
    bad = await env.client.post("/api/v1/ingest/url", json={"url": "file:///C:/Windows/win.ini"}, headers=H)
    assert bad.status_code == 422 and bad.json()["code"] == "URL_INVALID"


async def test_item_content_and_original(env: Env, tmp_path: Path) -> None:
    from dropmyinfo.adapters.inbound.http.routes import items
    from dropmyinfo.adapters.outbound.postgres.item_queries import ItemContentQueries

    ctx = env.client._transport.app.state.ctx  # type: ignore[attr-defined]
    ctx.services["item_content"] = ItemContentQueries(env.engine)
    ctx.services["blobs"] = FileSystemBlobStore(env.data)
    env.client._transport.app.include_router(items.router)  # type: ignore[attr-defined]

    data = b"%PDF-1.4\n% fake\n"
    r = await upload(env, data, "보고서.pdf", relative_path="과제/보고서.pdf")
    item_id = r.json()["item_id"]
    version_id = await env.scalar("SELECT current_version_id FROM items WHERE id = :i", i=item_id)
    async with env.engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO content_blocks (id, version_id, processor_version, ordinal, block_type, location, text) "
                "VALUES (gen_random_uuid(), :v, 'normalize@1', 0, 'paragraph', "
                "CAST(:loc AS jsonb), '넷째 쪽 본문')"
            ),
            {"v": version_id, "loc": '{"type": "pdf_page", "page": 4}'},
        )
    c = (await env.client.get(f"/api/v1/items/{item_id}/content")).json()
    assert c["viewer"] == "pdf" and c["original_inline"] is True
    assert c["blocks"][0]["label"] == "PDF 4쪽"
    assert c["metadata"]["page_count"] == 4

    o = await env.client.get(f"/api/v1/items/{item_id}/original")
    assert o.status_code == 200 and o.content == data
    assert o.headers["content-type"] == "application/pdf"
    assert o.headers["x-content-type-options"] == "nosniff"
    assert o.headers["content-disposition"].startswith("inline")
    d = await env.client.get(f"/api/v1/items/{item_id}/original?download=1")
    assert d.headers["content-disposition"].startswith("attachment")
    assert (
        await env.client.get("/api/v1/items/00000000-0000-0000-0000-000000000000/content")
    ).status_code == 404
