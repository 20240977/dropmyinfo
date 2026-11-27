"""구조화 JSON 로그 (NFR-MNT-004, NFR-SEC-009, FR-OPS-006).

원문·질문·메모 본문·토큰·인증 URL처럼 민감한 값은 키 이름으로 걸러 로그에 남기지 않는다.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
import time
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import structlog
from structlog.tracebacks import ExceptionDictTransformer

from dropmyinfo.domain.log_audit import SENSITIVE_KEYS

_BEARER = re.compile(r"(?i)bearer\s+[a-z0-9._\-]+")
_URL_SECRET = re.compile(r"(?i)([?&](code|state|token|access_token|id_token)=)[^&\s]+")


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return _URL_SECRET.sub(r"[제거됨]", _BEARER.sub("Bearer [제거됨]", value))
    if isinstance(value, dict):
        return {
            k: "[제거됨]" if isinstance(k, str) and k.lower() in SENSITIVE_KEYS else _clean(v)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def redact(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    """민감 키는 값을 지우고, 나머지 값(중첩 포함)에서 Bearer 토큰·URL 비밀값을 지운다."""
    for key in list(event_dict.keys()):
        if key.lower() in SENSITIVE_KEYS:
            event_dict[key] = "[제거됨]"
        else:
            event_dict[key] = _clean(event_dict[key])
    return event_dict


def configure_logging(service: str, level: str = "info", log_dir: Path | None = None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_dir is not None and log_dir.is_dir():
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_dir / f"{service}.log", maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
            )
        )
    logging.basicConfig(format="%(message)s", level=level.upper(), handlers=handlers, force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            # 예외 기록에 지역 변수를 넣지 않는다(원문·비밀번호가 지역 변수에 있을 수 있다)
            structlog.processors.ExceptionRenderer(ExceptionDictTransformer(show_locals=False)),
            redact,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        cache_logger_on_first_use=True,
    )
    structlog.contextvars.bind_contextvars(service=service)
    # uvicorn 접근 로그에는 쿼리 문자열(검색어)이 들어가므로 끈다
    logging.getLogger("uvicorn.access").disabled = True
    # httpx·httpcore는 INFO로 요청 URL 전체를 남긴다(사용자가 저장한 URL의 쿼리에 토큰이 있을 수 있다)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


LOG_RETENTION_DAYS = 30
LOG_MAX_BYTES = 10 * 1024 * 1024
LOG_BACKUPS = 5


def purge_old_logs(log_dir: Path, max_age_days: int = LOG_RETENTION_DAYS, now: float | None = None) -> int:
    """회전된 로그 파일(api.log.1 등)을 30일 뒤 지운다(Phase 46). 크기 상한은 파일당 10MB × 5개."""
    removed = 0
    if log_dir.is_dir():
        cut = (now if now is not None else time.time()) - max_age_days * 86400
        for f in log_dir.glob("*.log.*"):
            if f.stat().st_mtime < cut:
                f.unlink(missing_ok=True)
                removed += 1
    return removed
