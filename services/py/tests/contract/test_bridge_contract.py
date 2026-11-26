"""chatgpt-bridge 내부 API 계약 테스트 (docs/contracts/chatgpt-bridge-internal.md, Phase 25).

실행: DMI_BRIDGE_URL=http://chatgpt-bridge:8300 DMI_INTERNAL_TOKEN=... pytest -m contract tests/contract
Phase 26에서 브리지를 구현하기 전까지는 빨간 상태(연결 실패)가 정상이다.
연결된 계정이 필요한 검사(generate·stream)는 status가 connected·sharing일 때만 실행한다.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.contract

BASE = os.environ.get("DMI_BRIDGE_URL", "http://127.0.0.1:8300").rstrip("/")
TOKEN = os.environ.get("DMI_INTERNAL_TOKEN", "")
ERROR_CODES = {
    "AI_NOT_CONNECTED": 409,
    "AI_REAUTH_REQUIRED": 401,
    "AI_NO_PLAN_ACCESS": 403,
    "AI_LIMITED": 429,
    "AI_UNAVAILABLE": 503,
    "AI_BAD_REQUEST": 400,
    "AI_BAD_OUTPUT": 502,
    "AI_BRIDGE_FORBIDDEN": 401,
}


def client(token: str | None = TOKEN) -> httpx.Client:
    headers = {"X-DMI-Internal-Token": token} if token is not None else {}
    return httpx.Client(base_url=BASE, headers=headers, timeout=60)


def assert_error(r: httpx.Response) -> dict[str, Any]:
    body: dict[str, Any] = r.json()
    assert set(body) >= {"code", "message", "retryable"}
    assert body["code"] in ERROR_CODES
    assert r.status_code == ERROR_CODES[body["code"]]
    assert isinstance(body["retryable"], bool) and body["message"]
    return body


def status() -> dict[str, Any]:
    with client() as c:
        r = c.get("/internal/status")
    assert r.status_code == 200
    body: dict[str, Any] = r.json()
    return body


def test_requires_internal_token() -> None:
    with client(token=None) as c:
        r = c.get("/internal/status")
    assert r.status_code == 401
    assert assert_error(r)["code"] == "AI_BRIDGE_FORBIDDEN"


def test_status_shape_has_no_secrets() -> None:
    body = status()
    assert body["status"] in {"connected", "disconnected", "reauth_required"}
    assert isinstance(body["sharing"], bool)
    assert "account_label" in body and "model" in body
    text = json.dumps(body).lower()
    for secret in ("token", "refresh", "id_token", "@"):
        assert secret not in text


def test_connect_returns_openai_authorize_url() -> None:
    if status()["status"] == "connected":
        pytest.skip("이미 연결되어 있으면 새 로그인을 시작하지 않는다")
    with client() as c:
        r = c.post("/internal/connect")
    assert r.status_code == 200
    url = r.json()["authorize_url"]
    assert url.startswith("https://auth.openai.com/")
    assert "code_challenge_method=S256" in url and "state=" in url and "nonce=" in url
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A17832%2Fauth%2Fcallback" in url


def test_models_and_model_selection() -> None:
    st = status()
    with client() as c:
        r = c.get("/internal/models")
        if st["status"] != "connected":
            assert assert_error(r)["code"] in {"AI_NOT_CONNECTED", "AI_REAUTH_REQUIRED"}
            return
        assert r.status_code == 200
        models = r.json()["models"]
        assert models and all(set(m) == {"slug", "display_name"} for m in models)
        bad = c.put("/internal/model", json={"slug": "no-such-model"})
        assert assert_error(bad)["code"] == "AI_BAD_REQUEST"
        ok = c.put("/internal/model", json={"slug": models[0]["slug"]})
        assert ok.status_code == 200 and ok.json() == {"selected": models[0]["slug"]}


def needs_sharing() -> None:
    st = status()
    if not (st["status"] == "connected" and st["sharing"]):
        pytest.skip("플랜 사용 권한이 있는 연결이 필요하다")


def test_generate_json_schema() -> None:
    needs_sharing()
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
        "additionalProperties": False,
    }
    with client() as c:
        r = c.post(
            "/internal/generate",
            json={
                "instructions": "JSON으로만 답하세요.",
                "input": "제목: 계약 시험",
                "json_schema": schema,
                "model": None,
            },
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body["text"], str) and isinstance(body["json"], dict) and "title" in body["json"]
    assert body["model"]


def test_stream_events() -> None:
    needs_sharing()
    with (
        client() as c,
        c.stream(
            "POST",
            "/internal/stream",
            json={"instructions": "한 문장으로 답하세요.", "input": "안녕", "model": None},
        ) as r,
    ):
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events: list[tuple[str, dict[str, Any]]] = []
        current = ""
        for line in r.iter_lines():
            if line.startswith("event:"):
                current = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                events.append((current, json.loads(line.split(":", 1)[1])))
    kinds = [k for k, _ in events]
    assert kinds[-1] in {"done", "error"}
    assert set(kinds) <= {"delta", "done", "error"}
    if kinds[-1] == "done":
        assert "delta" in kinds
        done = events[-1][1]
        assert done["text"] == "".join(d["text"] for k, d in events if k == "delta")
    else:
        assert events[-1][1]["code"] in ERROR_CODES


def test_unknown_error_codes_are_never_leaked() -> None:
    with client() as c:
        r = c.post(
            "/internal/generate",
            json={"instructions": "", "input": "", "json_schema": None, "model": "no-such-model"},
        )
    assert r.status_code >= 400
    assert_error(r)
