"""호스트 에이전트 보안·측정 시험 (Phase 41): 토큰 없음·틀린 토큰·Origin 있음 거부, 허용 작업만, 실측값 형식."""

from __future__ import annotations

import json
import os
import secrets
import threading
import urllib.error
import urllib.request
from pathlib import Path

import psutil
import pytest

import dmi_agent

TOKEN = secrets.token_hex(32)


@pytest.fixture(scope="module")
def base(tmp_path_factory: pytest.TempPathFactory) -> str:
    f = tmp_path_factory.mktemp("agent") / "agent-token"
    f.write_text(TOKEN, encoding="utf-8")
    httpd = dmi_agent.serve(f, port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(url: str, token: str | None = TOKEN, origin: str | None = None, method: str = "GET") -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if origin:
        req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_binds_loopback_only(base: str) -> None:
    assert base.startswith("http://127.0.0.1:")


def test_rejects_without_or_wrong_token(base: str) -> None:
    assert call(f"{base}/v1/health", token=None) == (401, {"code": "TOKEN_REQUIRED"})
    assert call(f"{base}/v1/health", token="x" * 64)[0] == 401


def test_rejects_browser_origin_even_with_token(base: str) -> None:
    assert call(f"{base}/v1/metrics", origin="https://evil.example")[0] == 403
    assert call(f"{base}/v1/metrics", origin="http://127.0.0.1:17831")[0] == 403


def test_only_fixed_operations(base: str) -> None:
    assert call(f"{base}/v1/run?cmd=calc")[0] == 404
    assert call(f"{base}/v1/metrics", method="POST")[0] == 405
    assert call(f"{base}/../../etc/passwd")[0] == 404


def test_metrics_shape_and_close_to_os(base: str) -> None:
    status, m = call(f"{base}/v1/metrics")
    assert status == 200
    assert 0 <= m["cpu_percent"] <= 100 and m["cpu_count"] >= 1
    assert abs(m["memory"]["percent"] - psutil.virtual_memory().percent) <= 5  # 같은 시점 OS 값과 ±5%
    assert m["disks"] and all(0 <= d["percent"] <= 100 for d in m["disks"])
    assert m["bitlocker"]["status"] in ("on", "off", "unknown")  # 확인 중이면 unknown
    assert m["measured_at"].endswith("+00:00")


def test_port_cannot_be_shared(base: str) -> None:
    """다른 프로그램이 같은 포트를 함께 열어 에이전트를 사칭(토큰 가로채기)할 수 없다."""
    import socket

    port = int(base.rsplit(":", 1)[1])
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        with pytest.raises(OSError):
            s.bind(("127.0.0.1", port))
    finally:
        s.close()


def test_short_token_refused(tmp_path: Path) -> None:
    f = tmp_path / "t"
    f.write_text("short", encoding="utf-8")
    with pytest.raises(SystemExit):
        dmi_agent.load_token(f)


# ── 원본 열기 (Phase 42) ────────────────────────────────


def post(base: str, path: str, body: dict, origin: str | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode()
    req = urllib.request.Request(f"{base}{path}", data=data, method="POST")
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/json")
    if origin:
        req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture(scope="module")
def opened(base: str, tmp_path_factory: pytest.TempPathFactory) -> tuple[str, list[Path], str, Path]:
    import hashlib

    root = tmp_path_factory.mktemp("root")
    data = b"%PDF-1.4 test"
    sha = hashlib.sha256(data).hexdigest()
    f = root / "originals" / sha[:2] / sha[2:4] / sha
    f.parent.mkdir(parents=True)
    f.write_bytes(data)
    launched: list[Path] = []
    dmi_agent.Handler.data_root = root
    dmi_agent.Handler.launcher = staticmethod(launched.append)
    return base, launched, sha, f


def test_open_makes_read_only_copy_and_launches(opened: tuple) -> None:
    base, launched, sha, src = opened
    status, r = post(base, "/v1/open", {"sha256": sha, "ext": "pdf", "name": "../../과제 보고서.pdf"})
    assert status == 200 and r["name"] == "과제 보고서.pdf"
    copy = launched[-1]
    assert copy.read_bytes() == src.read_bytes() and copy != src
    assert not os.access(copy, os.W_OK)  # 읽기 전용 사본
    assert dmi_agent.OPEN_DIR_NAME in str(copy)  # 내부 원본 경로가 아니라 임시 사본을 연다


def test_open_rejects_executables_paths_and_browser(opened: tuple) -> None:
    base, launched, sha, src = opened
    before = len(launched)
    for ext in ("exe", "bat", "cmd", "ps1", "vbs", "js", "lnk", "msi", "scr", "hta"):
        assert post(base, "/v1/open", {"sha256": sha, "ext": ext, "name": "x"})[0] == 422
    assert post(base, "/v1/open", {"sha256": "../../Windows/System32/calc", "ext": "pdf"})[0] == 400
    assert post(base, "/v1/open", {"sha256": sha, "ext": "pdf"}, origin="https://evil.example")[0] == 403
    assert post(base, "/v1/open", {"sha256": sha, "ext": "pdf", "name": "a" * 5000})[0] == 413
    assert len(launched) == before  # 아무것도 열지 않았다


def test_open_refuses_tampered_original(opened: tuple) -> None:
    base, launched, sha, src = opened
    src.write_bytes(b"changed")
    assert post(base, "/v1/open", {"sha256": sha, "ext": "pdf"})[0] == 404
