"""API 보호(Host·Origin·CSRF), 오류 형식, 게이트 모드 (Phase 5, LOC-010, FR-OPS-006)."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
import pytest
import structlog
from fastapi import APIRouter

from dropmyinfo.adapters.inbound.http.app import create_app
from dropmyinfo.adapters.inbound.http.context import AppContext
from dropmyinfo.adapters.inbound.http.logging import configure_logging, redact
from dropmyinfo.application.gate_service import GateService
from dropmyinfo.domain.gate import GateState, decide_gate

INSTALL_ID = "8b0c4f0e-5a1b-4e9e-9c55-0d8c1f0f7a11"
HOST = "127.0.0.1:17831"
ORIGIN = f"http://{HOST}"
NOW = datetime(2026, 11, 25, tzinfo=UTC)


class MemoryInstallRepo:
    def __init__(self, row: tuple[str, bool] | None = None) -> None:
        self.row = row

    async def get(self) -> tuple[str, bool] | None:
        return self.row

    async def create(self, installation_id: UUID, created_at: datetime) -> None:
        self.row = (str(installation_id), False)

    async def confirm(self, now: datetime) -> None:
        assert self.row
        self.row = (self.row[0], True)


def write_install(config: Path, install_id: str | None = INSTALL_ID) -> None:
    config.mkdir(parents=True, exist_ok=True)
    if install_id:
        (config / "install.json").write_text(json.dumps({"installation_id": install_id}), encoding="utf-8")
    (config / "preflight.json").write_text(
        json.dumps({"path": "D:\\DropMyInfoData", "checks": [{"id": "onedrive", "status": "pass"}]}),
        encoding="utf-8",
    )


async def make_client(
    tmp: Path, repo: MemoryInstallRepo, install: str | None = INSTALL_ID
) -> httpx.AsyncClient:
    write_install(tmp / "config", install)
    gate = GateService(tmp / "config", tmp / "originals", repo)
    ctx = AppContext(gate=gate, allowed_hosts=(HOST,), allowed_origins=(ORIGIN,), clock=lambda: NOW)
    probe = APIRouter(prefix="/api/v1")

    @probe.post("/probe")
    async def _probe() -> dict[str, bool]:
        return {"ok": True}

    @probe.get("/probe")
    async def _probe_get() -> dict[str, bool]:
        return {"ok": True}

    app = create_app(ctx, extra_routers=(probe,))
    ctx.gate_snapshot = await gate.evaluate(NOW)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://{HOST}")


@pytest.fixture
async def ready_client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    client = await make_client(tmp_path, MemoryInstallRepo((INSTALL_ID, True)))
    async with client:
        yield client


async def test_health_reports_ready(ready_client: httpx.AsyncClient) -> None:
    r = await ready_client.get("/api/v1/system/health")
    assert r.json()["status"] == "ready"
    assert r.headers["x-request-id"].startswith("req_")


async def test_wrong_host_rejected(ready_client: httpx.AsyncClient) -> None:
    r = await ready_client.get("/api/v1/probe", headers={"host": "evil.example:17831"})
    assert r.status_code == 421
    assert r.json()["code"] == "HOST_NOT_ALLOWED"


async def test_mutation_requires_origin_and_csrf(ready_client: httpx.AsyncClient) -> None:
    r = await ready_client.post("/api/v1/probe", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert r.json()["code"] == "ORIGIN_NOT_ALLOWED"

    r = await ready_client.post("/api/v1/probe", headers={"origin": ORIGIN})
    assert r.json()["code"] == "CSRF_INVALID"

    token = (await ready_client.get("/api/v1/session")).json()["csrf_token"]
    r = await ready_client.post("/api/v1/probe", headers={"origin": ORIGIN, "x-dmi-csrf": token + "x"})
    assert r.status_code == 403

    r = await ready_client.post("/api/v1/probe", headers={"origin": ORIGIN, "x-dmi-csrf": token})
    assert r.status_code == 200


async def test_error_shape_for_unknown_route(ready_client: httpx.AsyncClient) -> None:
    body = (await ready_client.get("/api/v1/nope")).json()
    assert set(body) >= {"code", "user_message", "retryable", "details_ref"}
    assert body["code"] == "NOT_FOUND"


async def test_new_install_needs_confirmation_then_ready(tmp_path: Path) -> None:
    repo = MemoryInstallRepo(None)
    async with await make_client(tmp_path, repo) as client:
        gate = (await client.get("/api/v1/system/gate")).json()
        assert gate["state"] == "needs_confirmation"
        assert gate["data_root"] == "D:\\DropMyInfoData"
        assert repo.row == (INSTALL_ID, False)
        assert (await client.get("/api/v1/probe")).json()["code"] == "SYSTEM_GATE_BLOCKED"

        token = (await client.get("/api/v1/session")).json()["csrf_token"]
        r = await client.post("/api/v1/system/gate/confirm", headers={"origin": ORIGIN, "x-dmi-csrf": token})
        assert r.json()["state"] == "ready"
        assert (await client.get("/api/v1/probe")).status_code == 200


async def test_data_without_db_blocks(tmp_path: Path) -> None:
    blob = tmp_path / "originals" / "ab" / "cd" / ("ab" * 32)
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"x")
    async with await make_client(tmp_path, MemoryInstallRepo(None)) as client:
        gate = (await client.get("/api/v1/system/gate")).json()
        assert gate["state"] == "blocked"
        assert gate["reason_code"] == "DATABASE_EMPTY_WITH_DATA"
        assert (await client.get("/api/v1/system/health")).json()["status"] == "gate"


@pytest.mark.parametrize(
    ("install", "db", "confirmed", "data", "state", "reason"),
    [
        (None, None, False, False, GateState.BLOCKED, "INSTALL_MARKER_MISSING"),
        ("a", None, False, True, GateState.BLOCKED, "DATABASE_EMPTY_WITH_DATA"),
        ("a", "b", True, False, GateState.BLOCKED, "INSTALLATION_MISMATCH"),
        ("a", "a", True, True, GateState.READY, None),
        ("a", None, False, False, GateState.NEEDS_CONFIRMATION, None),
        ("a", "a", False, False, GateState.NEEDS_CONFIRMATION, None),
    ],
)
def test_gate_decision_table(
    install: str | None, db: str | None, confirmed: bool, data: bool, state: GateState, reason: str | None
) -> None:
    d = decide_gate(install, db, confirmed, data)
    assert d.state is state
    assert d.reason_code == reason


def test_redaction_removes_sensitive_values() -> None:
    event = redact(
        None,
        "info",
        {
            "query": "내 주민등록번호",
            "token": "abc",
            "path": "/cb?code=SECRET&state=XYZ",
            "auth": "Bearer eyJhbGciOi.payload",
            "item_id": "123",
        },
    )
    assert event["query"] == "[제거됨]"
    assert event["token"] == "[제거됨]"
    assert "SECRET" not in event["path"] and "XYZ" not in event["path"]
    assert "eyJ" not in event["auth"]
    assert event["item_id"] == "123"


def test_log_file_never_contains_body(tmp_path: Path) -> None:
    configure_logging("test", "info", tmp_path)
    structlog.get_logger().info("saved", body="비밀 메모 본문", item_id="1")
    for h in logging.getLogger().handlers:
        h.flush()
    text = (tmp_path / "test.log").read_text(encoding="utf-8")
    assert "비밀 메모 본문" not in text
    assert '"item_id": "1"' in text
    structlog.reset_defaults()
