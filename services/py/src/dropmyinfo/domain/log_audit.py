"""로그 감사 규칙 (Phase 43 D3, NFR-SEC-009, FR-OPS-006).

로그에 남으면 안 되는 것: 원문·질문 전문·메모 본문(→ 민감 키에 값이 그대로 남은 줄), 토큰(Bearer·JWT·
설치 비밀값), 인증 URL의 code·state. 검사기는 줄마다 규칙을 적용해 위반을 돌려준다. 위반 내용 자체를
다시 출력하지 않도록 위치와 규칙 이름만 돌려준다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass

REDACTED = "[제거됨]"
SENSITIVE_KEYS = frozenset(
    {
        "text", "body", "content", "query", "q", "question", "note", "notes", "password", "token",
        "access_token", "refresh_token", "id_token", "authorization", "cookie", "secret", "auth_url",
        "authorize_url", "snippet", "answer", "error_log",
    }
)  # fmt: skip
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bearer_token", re.compile(r"(?i)bearer\s+(?!\[제거됨\])[a-z0-9._\-]{8,}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}")),
    (
        "url_secret",
        re.compile(r"(?i)[?&](code|state|access_token|id_token|token)=(?!\[제거됨\]|%5B)[^&\s\"]{6,}"),
    ),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("csrf_header", re.compile(r"(?i)x-dmi-csrf\"?\s*[:=]\s*\"?[a-z0-9_-]{16,}")),
)


@dataclass(frozen=True)
class Finding:
    source: str
    line_no: int
    rule: str


def _sensitive_values(obj: object) -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in SENSITIVE_KEYS and v not in (None, "", REDACTED):
                yield k
            yield from _sensitive_values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _sensitive_values(v)


def audit_lines(
    source: str, lines: Iterable[str], secrets: Iterable[str] = (), sentinels: Iterable[str] = ()
) -> list[Finding]:
    """secrets: 설치 비밀값(에이전트 토큰·DB 비밀번호 등), sentinels: 시험에서 넣은 원문·질문 표지 문자열."""
    secret_list = [s for s in secrets if len(s) >= 8]
    sentinel_list = [s for s in sentinels if s]
    out: list[Finding] = []
    for no, line in enumerate(lines, 1):
        for name, rx in _RULES:
            if rx.search(line):
                out.append(Finding(source, no, name))
        if any(s in line for s in secret_list):
            out.append(Finding(source, no, "install_secret"))
        if any(s in line for s in sentinel_list):
            out.append(Finding(source, no, "content_sentinel"))
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                obj = json.loads(stripped)
            except ValueError:
                continue
            for key in _sensitive_values(obj):
                out.append(Finding(source, no, f"sensitive_key:{key}"))
    return out
