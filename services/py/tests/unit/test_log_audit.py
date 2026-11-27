"""Phase 43 D3: 로그 감사 — 검사기 규칙과, 실제 로그 설정이 민감 값을 남기지 않는지."""

from __future__ import annotations

import json
import logging
import logging.handlers
from pathlib import Path

import structlog

from dropmyinfo.adapters.inbound.http.logging import configure_logging, redact
from dropmyinfo.domain.log_audit import audit_lines

AGENT_TOKEN = "agt_" + "a1b2c3d4" * 6
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl"


def rules(lines: list[str], **kw: object) -> list[str]:
    return [f.rule for f in audit_lines("t", lines, **kw)]  # type: ignore[arg-type]


def test_auditor_flags_each_kind_of_leak() -> None:
    assert rules(['{"event":"x","query":"우리 회사 매출"}']) == ["sensitive_key:query"]
    assert rules(['{"event":"x","opts":{"question":"전문"}}']) == ["sensitive_key:question"]
    assert rules(["Authorization: Bearer abcdefgh12345678"]) == ["bearer_token"]
    assert rules([f"token {JWT}"]) == ["jwt"]
    assert rules(["GET https://auth.openai.com/cb?code=AbCdEf123456&state=zzzzzzzz"]) == ["url_secret"]
    assert rules([f"agent {AGENT_TOKEN}"], secrets=[AGENT_TOKEN]) == ["install_secret"]
    assert rules(["본문 SENTINEL_42 포함"], sentinels=["SENTINEL_42"]) == ["content_sentinel"]
    assert rules(["sk-" + "x" * 30]) == ["openai_key"]


def test_auditor_accepts_redacted_and_ordinary_lines() -> None:
    ok = [
        '{"event":"request","path":"/api/v1/search","duration_ms":3.1,"query":"[제거됨]"}',
        '{"event":"x","text":null,"note":""}',
        "Bearer [제거됨]",
        "https://auth.openai.com/cb?code=[제거됨]&state=[제거됨]",
        "uvicorn running on 0.0.0.0:8000",
    ]
    assert rules(ok, secrets=[AGENT_TOKEN]) == []


def test_redact_handles_nested_values() -> None:
    ev = redact(
        None,
        "info",
        {
            "event": "job",
            "options": {"question": "전문", "items": [{"text": "원문"}]},
            "detail": f"Bearer {AGENT_TOKEN}",
            "url": "https://x/cb?code=abcdef1234&x=1",
        },
    )
    flat = json.dumps(ev, ensure_ascii=False)
    assert "전문" not in flat and "원문" not in flat and AGENT_TOKEN not in flat and "abcdef1234" not in flat


def test_real_logging_config_does_not_leak_locals_or_sensitive_fields(tmp_path: Path) -> None:
    configure_logging("audit", "info", tmp_path)
    log = structlog.get_logger()
    secret_text = "SENTINEL_원문_9911"

    def boom(text: str) -> None:
        password = AGENT_TOKEN  # noqa: F841 — 지역 변수가 예외 기록에 나오면 안 된다
        raise ValueError("처리 실패")

    try:
        boom(secret_text)
    except ValueError:
        log.exception("step_failed", job="j1")
    log.info("search", query=secret_text, detail=f"Authorization: Bearer {AGENT_TOKEN}")
    for h in logging.getLogger().handlers:
        h.flush()
    body = (tmp_path / "audit.log").read_text(encoding="utf-8").splitlines()
    assert body, "로그 파일이 비어 있으면 안 된다"
    assert "step_failed" in "\n".join(body)
    assert audit_lines("audit.log", body, [AGENT_TOKEN], [secret_text]) == []
    structlog.reset_defaults()
    logging.basicConfig(force=True)


def test_log_rotation_limits_and_30_day_cleanup(tmp_path: Path) -> None:
    import os
    import time

    from dropmyinfo.adapters.inbound.http.logging import LOG_BACKUPS, LOG_MAX_BYTES, purge_old_logs

    configure_logging("rot", "info", tmp_path)
    handler = next(
        h for h in logging.getLogger().handlers if isinstance(h, logging.handlers.RotatingFileHandler)
    )
    assert handler.maxBytes == LOG_MAX_BYTES == 10 * 1024 * 1024 and handler.backupCount == LOG_BACKUPS == 5
    old, fresh = tmp_path / "api.log.3", tmp_path / "api.log.1"
    for f in (old, fresh):
        f.write_text("x", encoding="utf-8")
    now = time.time()
    os.utime(old, (now - 31 * 86400, now - 31 * 86400))
    assert purge_old_logs(tmp_path, now=now) == 1
    assert not old.exists() and fresh.exists() and (tmp_path / "rot.log").exists()
    structlog.reset_defaults()
    logging.basicConfig(force=True)
