"""로컬 사용 이벤트 (Phase 46, PRD UI-12). 외부로 보내지 않고 DB `usage_events`에만 남긴다.

원문·검색어 전문·메모·파일 이름은 담지 않는다. 이벤트마다 허용한 속성만 남기고, 값은 숫자·참거짓이나
짧은 영문 토큰(형식·단계·오류 코드 같은 열거값)만 받는다. 한국어 문장이나 긴 글은 저장 전에 버린다.
"""

from __future__ import annotations

import re
from typing import Any

ALLOWED: dict[str, frozenset[str]] = {
    "ingest_started": frozenset({"ext", "kind"}),
    "ingest_completed": frozenset({"ext", "state", "duration_ms"}),
    "ingest_failed": frozenset({"ext", "step", "code"}),
    "search_submitted": frozenset({"mode", "result_count", "latency_ms", "query_chars", "filtered"}),
    "search_result_opened": frozenset({"rank", "mode"}),
    "source_location_opened": frozenset({"location_type"}),
    "answer_generated": frozenset({"kind", "state", "citations"}),
    "citation_opened": frozenset({"rank"}),
    "classification_corrected": frozenset({"field"}),
    "explorer_entered": frozenset({"mode", "view"}),
    "node_opened": frozenset({"mode"}),
    "export_completed": frozenset({"items", "bytes"}),
    "restore_completed": frozenset({"items", "ok"}),
}
# 브라우저가 보낼 수 있는 이벤트(나머지는 서버가 직접 기록한다)
CLIENT_EVENTS = frozenset(
    {
        "search_submitted", "search_result_opened", "source_location_opened", "citation_opened",
        "classification_corrected", "explorer_entered", "node_opened",
    }
)  # fmt: skip
_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,32}$")
RETENTION_DAYS = 180


class UsageRejected(ValueError):
    pass


def sanitize(name: str, props: dict[str, Any] | None) -> dict[str, Any]:
    """허용한 이벤트·속성만 남긴다. 알 수 없는 이벤트는 거부한다."""
    allowed = ALLOWED.get(name)
    if allowed is None:
        raise UsageRejected(name)
    out: dict[str, Any] = {}
    for k, v in (props or {}).items():
        if k not in allowed:
            continue
        if isinstance(v, bool):
            out[k] = v
        elif isinstance(v, int | float):
            if v == v and abs(v) < 1e12:  # NaN·지나치게 큰 값 제외
                out[k] = round(v, 1) if isinstance(v, float) else v
        elif isinstance(v, str) and _TOKEN.match(v):
            out[k] = v
    return out
