"""암호 문서 비밀번호 전달 (FR-EXT-010).

비밀번호는 DB·로그·디스크·큐 메시지에 남기지 않는다. API 프로세스 메모리에 10분만 두고,
worker가 내부 전용 주소로 한 번 가져가면 바로 지운다.
"""

from __future__ import annotations

import hmac
import threading
import time
from pathlib import Path
from uuid import UUID

TTL_SECONDS = 600


class JobSecrets:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[UUID, tuple[str, float]] = {}

    def put(self, job_id: UUID, password: str) -> None:
        with self._lock:
            self._purge()
            self._items[job_id] = (password, time.monotonic() + TTL_SECONDS)

    def take(self, job_id: UUID) -> str | None:
        with self._lock:
            self._purge()
            item = self._items.pop(job_id, None)
        return item[0] if item else None

    def _purge(self) -> None:
        now = time.monotonic()
        for k in [k for k, (_, exp) in self._items.items() if exp < now]:
            del self._items[k]


def read_internal_token(config_dir: Path) -> str:
    p = config_dir / "app-secret.key"
    return p.read_text(encoding="utf-8").strip() if p.is_file() else ""


def token_ok(expected: str, given: str | None) -> bool:
    return bool(expected) and given is not None and hmac.compare_digest(expected, given)
