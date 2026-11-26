"""URL·YouTube 수집 (Phase 23): SSRF 방어 코퍼스, 리디렉션 재검사, 크기 제한, 본문·자막 추출."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from dropmyinfo.adapters.inbound.worker.steps import UrlExtractStep, load_extracted
from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.adapters.outbound.web import fetcher as F
from dropmyinfo.adapters.outbound.web.content import (
    group_segments,
    html_document,
    parse_json3,
    pick_subtitle,
    youtube_document,
    youtube_id,
)
from dropmyinfo.application.ports.pipeline import JobInfo, Outcome, StepContext, StepError
from dropmyinfo.domain.document import location_label

PUBLIC = "93.184.215.14"


def resolver(table: dict[str, list[str]]) -> F.Resolver:
    return lambda host, port: table.get(host, [PUBLIC])


# ── SSRF 코퍼스 ─────────────────────────────────────────────

BLOCKED = [
    "http://127.0.0.1/",
    "http://localhost/admin",
    "http://foo.localhost/",
    "http://[::1]/",
    "http://10.0.0.5/",
    "http://172.16.3.4/",
    "http://192.168.0.1/",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.64.0.1/",
    "http://0.0.0.0/",
    "http://[::ffff:127.0.0.1]/",
    "http://224.0.0.1/",
    "http://[fe80::1]/",
    "http://[fc00::1]/",
    "ftp://example.com/file",
    "file:///etc/passwd",
    "gopher://example.com/",
    "http://example.com:8080/",
    "https://example.com:22/",
    "http://user:pw@example.com/",
    "http://printer.local/",
    "http://metadata.google.internal/",
]


@pytest.mark.parametrize("url", BLOCKED)
def test_blocked_urls(url: str) -> None:
    with pytest.raises(F.UrlBlocked):
        F.check_url(url, resolver({}))


def test_dns_names_resolving_to_internal_or_mixed_addresses_are_blocked() -> None:
    table = {"evil.example": ["10.1.2.3"], "mixed.example": [PUBLIC, "127.0.0.1"], "decimal": ["127.0.0.1"]}
    for host in ("evil.example", "mixed.example", "decimal"):
        with pytest.raises(F.UrlBlocked):
            F.check_url(f"http://{host}/", resolver(table))


def test_public_urls_allowed() -> None:
    assert F.check_url("https://example.com/a?b=1", resolver({})) == ("example.com", 443, [PUBLIC])
    assert F.check_url("http://Example.COM./", resolver({}))[0] == "example.com"


class Routes:
    """가짜 웹: (호스트, 경로) → 응답."""

    def __init__(self, pages: dict[str, httpx.Response]) -> None:
        self.pages = pages
        self.seen: list[str] = []

    def transport_for(self) -> type[httpx.HTTPTransport]:
        routes = self

        class T(httpx.HTTPTransport):
            def __init__(self, host: str, ip: str) -> None:
                super().__init__()
                self.host = host

            def handle_request(self, request: httpx.Request) -> httpx.Response:
                key = f"{self.host}{request.url.path}"
                routes.seen.append(key)
                resp = routes.pages.get(key, httpx.Response(404))
                return httpx.Response(
                    resp.status_code, headers=resp.headers, content=resp.content, request=request
                )

        return T


def test_redirects_are_rechecked_and_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    web = Routes(
        {
            "example.com/start": httpx.Response(302, headers={"location": "http://inner.example/secret"}),
            "example.com/loop": httpx.Response(302, headers={"location": "/loop"}),
            "example.com/ok": httpx.Response(
                200, headers={"content-type": "text/html; charset=utf-8"}, content=b"<p>hi</p>"
            ),
            "example.com/r1": httpx.Response(301, headers={"location": "/ok"}),
        }
    )
    monkeypatch.setattr(F, "_PinnedTransport", web.transport_for())
    res = resolver({"inner.example": ["10.0.0.9"]})
    with pytest.raises(F.UrlBlocked):
        F.fetch("http://example.com/start", res)  # 리디렉션 대상이 내부망
    with pytest.raises(F.FetchFailed, match="리디렉션"):
        F.fetch("http://example.com/loop", res)
    assert web.seen.count("example.com/loop") == F.MAX_REDIRECTS + 1
    ok = F.fetch("http://example.com/r1", res)
    assert ok.url == "http://example.com/ok" and ok.content_type == "text/html" and ok.body == b"<p>hi</p>"


def test_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    web = Routes(
        {"example.com/big": httpx.Response(200, headers={"content-type": "text/plain"}, content=b"x" * 2048)}
    )
    monkeypatch.setattr(F, "_PinnedTransport", web.transport_for())
    with pytest.raises(F.FetchFailed, match="너무 큽니다"):
        F.fetch("http://example.com/big", resolver({}), max_bytes=1024)


# ── 본문·YouTube ───────────────────────────────────────────


HTML = """<html><head><title>소켓 서버 만들기</title><meta name="author" content="김개발">
<meta property="article:published_time" content="2026-11-20"></head>
<body><nav>메뉴 홈 소개</nav><script>alert('x')</script>
<article><h1>소켓 서버 만들기</h1><p>이 글은 파이썬으로 TCP 소켓 서버를 만드는 과정을 단계별로 설명한다. 먼저 소켓을 열고 주소에 바인드한다.</p>
<p>다음으로 listen과 accept를 호출해 클라이언트 연결을 받고, 요청마다 스레드를 만들어 동시에 처리한다.</p></article>
<footer>저작권</footer></body></html>"""


def test_html_document_keeps_body_and_metadata_not_scripts() -> None:
    doc = html_document(HTML.encode(), "https://blog.example/socket", 1_795_000_000)
    meta = {
        b.location["field"]: b.extra["value"] for b in doc.blocks if b.block_type == "metadata" and b.extra
    }
    assert meta["title"] == "소켓 서버 만들기"
    assert meta["url"] == "https://blog.example/socket"
    body = " ".join(b.text for b in doc.blocks if b.block_type == "paragraph")
    assert "listen과 accept" in body
    assert "alert" not in body
    first = next(b for b in doc.blocks if b.block_type == "paragraph")
    assert location_label(first.location) == "웹 문단 1"


def test_youtube_ids() -> None:
    assert youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10") == "dQw4w9WgXcQ"
    assert youtube_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube_id("https://www.youtube.com/shorts/abcDEF12345") == "abcDEF12345"
    assert youtube_id("https://example.com/watch?v=dQw4w9WgXcQ") is None
    assert youtube_id("https://www.youtube.com/watch?v=<script>") is None


JSON3 = json.dumps(
    {
        "events": [
            {"tStartMs": 0, "dDurationMs": 4000, "segs": [{"utf8": "안녕하세요 오늘은"}]},
            {"tStartMs": 5000, "dDurationMs": 3000, "segs": [{"utf8": "소켓 프로그래밍을"}]},
            {"tStartMs": 31000, "dDurationMs": 5000, "segs": [{"utf8": "배워 봅니다"}]},
            {"tStartMs": 40000, "segs": [{"utf8": "\n"}]},
        ]
    }
).encode()


def test_subtitles_grouped_by_30_seconds_with_media_time() -> None:
    blocks = group_segments(parse_json3(JSON3))
    assert [b.text for b in blocks] == ["안녕하세요 오늘은 소켓 프로그래밍을", "배워 봅니다"]
    assert blocks[1].location == {"type": "media_time", "start_s": 31, "end_s": 36}
    assert location_label(blocks[1].location) == "0분 31초"


def test_youtube_document_prefers_manual_korean_subtitles_and_handles_none() -> None:
    info = {
        "title": "소켓 강의",
        "uploader": "채널",
        "upload_date": "20261101",
        "description": "네트워크 기초",
        "subtitles": {"ko": [{"ext": "vtt", "url": "v"}, {"ext": "json3", "url": "https://sub/ko"}]},
        "automatic_captions": {"en": [{"ext": "json3", "url": "https://sub/en"}]},
    }
    assert pick_subtitle(info) == ("ko", "https://sub/ko")
    doc = youtube_document("https://youtu.be/abcdefgh", info, lambda u: JSON3, 1_795_000_000)
    assert any(b.location.get("type") == "media_time" for b in doc.blocks)
    assert doc.title_hint == "소켓 강의" and not doc.warnings
    bare = youtube_document("https://youtu.be/abcdefgh", {"title": "자막 없음"}, lambda u: b"", 0)
    assert bare.warnings and all(b.location.get("type") != "media_time" for b in bare.blocks)


# ── 처리 단계 ───────────────────────────────────────────────


def url_job(blobs: FileSystemBlobStore, url: str) -> JobInfo:
    sha = blobs.put([url.encode()]).sha256
    return JobInfo(
        id=uuid4(), item_id=uuid4(), version_id=uuid4(), kind="ingest", state="running", current_step="extract",
        attempt_count=1, options={}, processing_state="EXTRACTING", ai_state="AI_NOT_REQUESTED", item_kind="url",
        ext="URL", mime="text/uri-list", blob_sha256=sha, original_name=url,
    )  # fmt: skip


def test_url_step_saves_snapshot_and_blocks(tmp_path: Path) -> None:
    blobs = FileSystemBlobStore(tmp_path)
    job = url_job(blobs, "https://blog.example/socket")
    page = F.FetchResult("https://blog.example/socket", 200, "text/html", HTML.encode(), 1_795_000_000)
    step = UrlExtractStep(blobs, tmp_path / "n", fetcher=lambda u: page)
    res = step(StepContext(job, "extract", {}))
    assert res.outcome is Outcome.OK
    assert blobs.path_of(res.output_ref["snapshot"]).read_bytes() == HTML.encode()
    doc = load_extracted(tmp_path / "n", job.version_id)
    assert doc is not None and doc.title_hint == "소켓 서버 만들기"


def test_url_step_errors(tmp_path: Path) -> None:
    blobs = FileSystemBlobStore(tmp_path)

    def blocked(u: str) -> Any:
        raise F.UrlBlocked("x")

    def down(u: str) -> Any:
        raise F.FetchFailed("x")

    def removed(u: str) -> Any:
        raise RuntimeError("ERROR: [youtube] abc: Video unavailable. This video has been removed")

    with pytest.raises(StepError) as e1:
        UrlExtractStep(blobs, tmp_path / "n", fetcher=blocked)(
            StepContext(url_job(blobs, "http://a.example/"), "extract", {})
        )
    assert e1.value.code == "URL_BLOCKED_PRIVATE" and not e1.value.retryable
    with pytest.raises(StepError) as e2:
        UrlExtractStep(blobs, tmp_path / "n", fetcher=down)(
            StepContext(url_job(blobs, "http://b.example/"), "extract", {})
        )
    assert e2.value.code == "URL_FETCH_FAILED" and e2.value.retryable
    with pytest.raises(StepError) as e3:
        UrlExtractStep(blobs, tmp_path / "n", yt_info=removed)(
            StepContext(url_job(blobs, "https://youtu.be/abcdefgh"), "extract", {})
        )
    assert e3.value.code == "URL_FETCH_FAILED" and not e3.value.retryable
