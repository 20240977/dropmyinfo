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


def _mount_items(env: Env) -> None:
    """자료 API 라우터와 편집 서비스를 테스트 앱에 붙인다."""
    from dropmyinfo.adapters.inbound.http.routes import items
    from dropmyinfo.adapters.outbound.postgres.item_edits import PgItemEditRepository
    from dropmyinfo.adapters.outbound.postgres.item_queries import ItemContentQueries
    from dropmyinfo.application.edit_service import EditService

    app = env.client._transport.app  # type: ignore[attr-defined]
    ctx = app.state.ctx
    if "edits" in ctx.services:
        return
    blobs = FileSystemBlobStore(env.data)
    ctx.services["item_content"] = ItemContentQueries(env.engine)
    ctx.services["blobs"] = blobs
    ctx.services["edits"] = EditService(PgItemEditRepository(env.engine), blobs, env.queue, lambda: NOW)
    app.include_router(items.router)


async def test_note_edit_creates_new_version_and_keeps_old(env: Env) -> None:
    _mount_items(env)
    r = await env.client.post("/api/v1/ingest/text", json={"body": "첫 내용\n둘째 줄", "tags": []}, headers=H)
    item_id = r.json()["item_id"]
    v1 = await env.scalar("SELECT current_version_id FROM items WHERE id = :i", i=item_id)
    v1_sha = await env.scalar("SELECT blob_sha256 FROM item_versions WHERE id = :v", v=v1)

    bad = await env.client.post(
        f"/api/v1/items/{item_id}/versions",
        json={"base_version_id": "00000000-0000-0000-0000-000000000001", "body": "x"},
        headers=H,
    )
    assert bad.status_code == 409 and bad.json()["code"] == "VERSION_CONFLICT"

    ok = await env.client.post(
        f"/api/v1/items/{item_id}/versions",
        json={"base_version_id": str(v1), "body": "고친 내용", "title": "내 제목"},
        headers=H,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["version_no"] == 2
    assert await env.scalar("SELECT count(*) FROM item_versions WHERE item_id = :i", i=item_id) == 2
    assert (env.data / "originals" / v1_sha[:2] / v1_sha[2:4] / v1_sha).read_text(
        "utf-8"
    ) == "첫 내용\n둘째 줄"
    assert await env.scalar("SELECT display_title FROM items WHERE id = :i", i=item_id) == "내 제목"
    assert await env.scalar("SELECT system_title FROM items WHERE id = :i", i=item_id) == "고친 내용"
    assert await env.scalar(
        "SELECT kind FROM jobs WHERE item_id = :i ORDER BY created_at DESC, kind LIMIT 1", i=item_id
    ) in ("reprocess", "ingest")
    assert (
        await env.scalar("SELECT count(*) FROM jobs WHERE item_id = :i AND kind = 'reprocess'", i=item_id)
        == 1
    )
    fields = await env.scalar(
        "SELECT string_agg(field, ',' ORDER BY field) FROM revisions WHERE entity_id = :i", i=item_id
    )
    assert fields == "body,title"

    # 옛 버전 기준으로 다시 저장하면 충돌
    stale = await env.client.post(
        f"/api/v1/items/{item_id}/versions", json={"base_version_id": str(v1), "body": "또"}, headers=H
    )
    assert stale.status_code == 409

    h = (await env.client.get(f"/api/v1/items/{item_id}/history")).json()["entries"]
    assert h[-1]["field"] == "created"
    body_rev = next(e for e in h if e["field"] == "body")
    assert body_rev["before"]["preview"] == "첫 내용 둘째 줄"
    assert body_rev["after"] == {"version_no": 2, "preview": "고친 내용"}
    assert body_rev["actor"] == "user"


async def test_external_file_is_not_editable(env: Env) -> None:
    _mount_items(env)
    r = await upload(env, b"plain text file", "a.txt")
    item_id = r.json()["item_id"]
    v1 = await env.scalar("SELECT current_version_id FROM items WHERE id = :i", i=item_id)
    res = await env.client.post(
        f"/api/v1/items/{item_id}/versions", json={"base_version_id": str(v1), "body": "x"}, headers=H
    )
    assert res.status_code == 422 and res.json()["code"] == "NOT_EDITABLE"


async def test_annotation_title_tags_are_separate_and_audited(env: Env) -> None:
    _mount_items(env)
    r = await upload(env, b"report body", "report.txt")
    item_id = r.json()["item_id"]
    a = await env.client.put(f"/api/v1/items/{item_id}/annotation", json={"body": "내 메모"}, headers=H)
    assert a.json() == {"changed": True}
    same = await env.client.put(f"/api/v1/items/{item_id}/annotation", json={"body": "내 메모"}, headers=H)
    assert same.json() == {"changed": False}
    assert (await env.client.get(f"/api/v1/items/{item_id}/annotation")).json()["body"] == "내 메모"
    # 원문(블롭)은 그대로
    assert await env.scalar("SELECT count(*) FROM item_versions WHERE item_id = :i", i=item_id) == 1

    p = await env.client.patch(
        f"/api/v1/items/{item_id}",
        json={"title": "보고서", "tags": ["과제", " 과제 ", "네트워크"]},
        headers=H,
    )
    assert p.json() == {"changed": True}
    assert await env.scalar("SELECT display_title FROM items WHERE id = :i", i=item_id) == "보고서"
    # 제목만 비우면 자동 제목으로 돌아가고 태그는 그대로
    await env.client.patch(f"/api/v1/items/{item_id}", json={"title": ""}, headers=H)
    assert await env.scalar("SELECT display_title FROM items WHERE id = :i", i=item_id) == "report"
    tags = await env.scalar(
        "SELECT string_agg(t.name, ',' ORDER BY t.name) FROM item_tags it JOIN tags t ON t.id = it.tag_id "
        "WHERE it.item_id = :i",
        i=item_id,
    )
    assert tags == "과제,네트워크"
    h = (await env.client.get(f"/api/v1/items/{item_id}/history")).json()["entries"]
    assert [e["field"] for e in h].count("title") == 2
    tag_rev = next(e for e in h if e["field"] == "tags")
    assert tag_rev["before"] == [] and tag_rev["after"] == ["과제", "네트워크"]
    ann = next(e for e in h if e["field"] == "annotation")
    assert ann["before"] is None and ann["after"] == "내 메모"


async def test_ai_preview_sensitive_allow_and_audit(env: Env) -> None:
    """민감 자료 전송 차단·자료별 허용·감사 기록 (Phase 27)."""
    from dropmyinfo.adapters.outbound.postgres.ai_repo import PgAiRepository

    repo = PgAiRepository(env.engine)
    r = await upload(env, "계좌 1002-123-456789".encode(), "account.txt")
    item_id = r.json()["item_id"]
    from uuid import UUID

    iid = UUID(item_id)
    async with env.engine.begin() as conn:
        await conn.execute(text("UPDATE items SET sensitivity = 'sensitive' WHERE id = :i"), {"i": iid})
    p = await repo.preview([iid], None)
    assert p.item_count == 1 and p.sensitive_items[0]["id"] == item_id
    assert await repo.set_ai_allowed(iid, True, NOW) is True
    p2 = await repo.preview([iid], None)
    assert p2.sensitive_items == [] and p2.allowed_sensitive_count == 1
    assert (
        await env.scalar(
            "SELECT count(*) FROM revisions WHERE entity_id = :i AND field = 'ai_allowed'", i=iid
        )
        == 1
    )
    await repo.put_settings({"background_analysis": True}, NOW)
    assert (await repo.get_settings())["background_analysis"] is True
    await repo.record("question", [iid], 2, 300, "GPT", "ok", NOW)
    rows = await repo.transmissions(10)
    assert rows[0]["item_count"] == 1 and rows[0]["char_count"] == 300 and "text" not in rows[0]


# --- Phase 44: 업로드 완료 중 크래시 (NFR-REL-002·003). 예외로 "그 지점에서 프로세스가 죽음"을 흉내 낸다 ---


class Crash(Exception):
    pass


async def _start(env: Env, data: bytes, name: str, **extra: Any) -> str:
    sha = hashlib.sha256(data).hexdigest()
    r = await env.client.post(
        "/api/v1/uploads",
        json={"sha256": sha, "size": len(data), "filename": name, "part_size": 1024, **extra},
        headers=H,
    )
    up = r.json()
    await env.client.put(f"/api/v1/uploads/{up['upload_id']}/parts/0", content=data, headers=H)
    return str(up["upload_id"])


def _service(env: Env) -> UploadService:
    app = env.client._transport.app  # type: ignore[attr-defined]
    svc: UploadService = app.state.ctx.service("uploads")
    return svc


@pytest.mark.parametrize("policy", ["add_source", "new_item"])
async def test_crash_after_db_commit_before_upload_marked_done(
    env: Env, policy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DB 커밋 직후(큐 전송·응답 전) 크래시 → 재시도해도 자료는 하나."""
    data = f"크래시 시험 {policy}".encode()
    uid = await _start(env, data, "c.txt", duplicate_policy=policy)
    repo = _service(env)._repo
    real = repo.create_item
    calls = {"n": 0}

    async def commit_then_crash(*a: Any, **k: Any) -> Any:
        out = await real(*a, **k)
        calls["n"] += 1
        if calls["n"] == 1:
            raise Crash()
        return out

    monkeypatch.setattr(repo, "create_item", commit_then_crash)
    with pytest.raises(Crash):
        await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    retry = await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    assert retry.status_code == 200, retry.text
    assert await env.scalar("SELECT count(*) FROM items") == 1
    assert await env.scalar("SELECT count(*) FROM item_versions") == 1
    assert await env.scalar("SELECT count(*) FROM jobs") == 1


async def test_crash_after_original_saved_before_db(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    """원본 저장 직후·DB 등록 전 크래시 → 원본만 남고(무결성 검사가 찾는다), 재시도하면 자료 하나·원본 하나."""
    data = b"orphan then retry"
    uid = await _start(env, data, "o.txt")
    repo = _service(env)._repo
    real = repo.create_item
    calls = {"n": 0}

    async def crash_once(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise Crash()
        return await real(*a, **k)

    monkeypatch.setattr(repo, "create_item", crash_once)
    with pytest.raises(Crash):
        await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    sha = hashlib.sha256(data).hexdigest()
    assert (env.data / "originals" / sha[:2] / sha[2:4] / sha).is_file()
    assert await env.scalar("SELECT count(*) FROM items") == 0
    retry = await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    assert retry.status_code == 200, retry.text
    assert await env.scalar("SELECT count(*) FROM items") == 1
    assert await env.scalar("SELECT count(*) FROM blobs") == 1
    files = [p for p in (env.data / "originals").rglob("*") if p.is_file() and ".tmp" not in p.parts]
    assert len(files) == 1


async def test_crash_before_enqueue_is_recovered_by_reconciler(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DB 커밋 후 큐 전송 전 크래시 → 작업은 queued로 남고 reconciler가 다시 보낸다."""
    from datetime import timedelta

    from sqlalchemy import create_engine

    from dropmyinfo.adapters.outbound.postgres.job_store import PgJobStore

    data = b"lost queue message"
    uid = await _start(env, data, "q.txt")

    def lost(*a: Any, **k: Any) -> None:
        raise Crash()

    monkeypatch.setattr(env.queue, "enqueue", lost)
    with pytest.raises(Crash):
        await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    assert await env.scalar("SELECT state FROM jobs") == "queued"
    url = env.engine.url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
    store = PgJobStore(create_engine(url))
    later = NOW + timedelta(minutes=10)
    stale = store.stale_jobs(later, later - timedelta(minutes=5), later - timedelta(minutes=2))
    assert [step for _, step in stale] == ["extract"]


async def test_concurrent_completes_and_concurrent_drops_make_one_item(env: Env) -> None:
    """같은 업로드의 완료 연타, 같은 파일을 두 곳에서 동시에 드롭 → 자료 하나 (Phase 44 동시성)."""
    data = b"same file dropped twice at once"
    uid = await _start(env, data, "a.txt")
    rs = await asyncio.gather(
        *[env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H) for _ in range(5)]
    )
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    assert len({r.json()["item_id"] for r in rs}) == 1
    u1, u2, u3 = [await _start(env, data, f"copy{i}.txt") for i in range(3)]
    rs = await asyncio.gather(
        *[env.client.post(f"/api/v1/uploads/{u}/complete", headers=H) for u in (u1, u2, u3)]
    )
    assert all(r.status_code == 200 for r in rs), [r.text for r in rs]
    assert len({r.json()["item_id"] for r in rs}) == 1
    assert await env.scalar("SELECT count(*) FROM items") == 1
    assert await env.scalar("SELECT count(*) FROM jobs") == 1


async def test_disk_full_reports_storage_full_and_retry_succeeds(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """디스크 부족(ENOSPC) → 507 STORAGE_FULL(재시도 가능), 아무것도 만들지 않음. 공간이 생기면 같은 업로드를 다시 완료."""
    import errno

    data = b"disk full then ok"
    uid = await _start(env, data, "full.txt")
    blobs = _service(env)._blobs
    real = blobs.put

    def full(*a: Any, **k: Any) -> Any:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(blobs, "put", full)
    r = await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    assert r.status_code == 507 and r.json()["code"] == "STORAGE_FULL" and r.json()["retryable"] is True
    assert await env.scalar("SELECT count(*) FROM items") == 0
    monkeypatch.setattr(blobs, "put", real)
    ok = await env.client.post(f"/api/v1/uploads/{uid}/complete", headers=H)
    assert ok.status_code == 200, ok.text
    assert await env.scalar("SELECT count(*) FROM items") == 1
