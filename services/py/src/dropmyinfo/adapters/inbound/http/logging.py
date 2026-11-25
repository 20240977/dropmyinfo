"""구조화 JSON 로그 (NFR-MNT-004, NFR-SEC-009, FR-OPS-006).

원문·질문·메모 본문·토큰·인증 URL처럼 민감한 값은 키 이름으로 걸러 로그에 남기지 않는다.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import structlog

SENSITIVE_KEYS = frozenset(
    {
        "text", "body", "content", "query", "q", "question", "note", "notes", "password", "token",
        "access_token", "refresh_token", "id_token", "authorization", "cookie", "secret", "auth_url",
        "authorize_url", "snippet", "answer", "error_log",
    }
)  # fmt: skip
_BEARER = re.compile(r"(?i)bearer\s+[a-z0-9._\-]+")
_URL_SECRET = re.compile(r"(?i)([?&](code|state|token|access_token|id_token)=)[^&\s]+")


def redact(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    for key in list(event_dict.keys()):
        if key.lower() in SENSITIVE_KEYS:
            event_dict[key] = "[제거됨]"
        elif isinstance(event_dict[key], str):
            value = _BEARER.sub("Bearer [제거됨]", event_dict[key])
            event_dict[key] = _URL_SECRET.sub(r"\1[제거됨]", value)
    return event_dict


def configure_logging(service: str, level: str = "info", log_dir: Path | None = None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_dir is not None and log_dir.is_dir():
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_dir / f"{service}.log", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
            )
        )
    logging.basicConfig(format="%(message)s", level=level.upper(), handlers=handlers, force=True)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            structlog.processors.dict_tracebacks,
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
