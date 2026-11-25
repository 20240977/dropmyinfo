"""worker → api 내부 비밀값 조회 (암호 문서 비밀번호를 메모리에서 한 번만 받아 온다)."""

from __future__ import annotations

from uuid import UUID

import httpx


class SecretFetcher:
    def __init__(self, api_url: str, token: str) -> None:
        self._url = api_url.rstrip("/")
        self._token = token

    def take_password(self, job_id: UUID) -> str | None:
        try:
            r = httpx.get(
                f"{self._url}/api/v1/internal/job-secret/{job_id}",
                headers={"X-DMI-Internal": self._token},
                timeout=10,
            )
        except httpx.HTTPError:
            return None
        if r.status_code != 200:
            return None
        value = r.json().get("password")
        return str(value) if value else None
