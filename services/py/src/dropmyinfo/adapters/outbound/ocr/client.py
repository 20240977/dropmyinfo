"""OCR 서비스 클라이언트 (ocr 컨테이너 HTTP)."""

from __future__ import annotations

from typing import Any

import httpx


class OcrUnavailable(Exception):
    pass


class OcrClient:
    def __init__(self, base_url: str, timeout_s: float = 300.0) -> None:
        self._url = base_url.rstrip("/")
        self._timeout = timeout_s

    def ocr(
        self, image: bytes, *, enhance: bool = False, psm: int = 4, langs: str = "kor+eng"
    ) -> dict[str, Any]:
        try:
            r = httpx.post(
                f"{self._url}/ocr",
                params={"langs": langs, "psm": psm, "enhance": str(enhance).lower()},
                content=image,
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise OcrUnavailable(str(exc)) from exc
        if r.status_code >= 500:
            raise OcrUnavailable(f"HTTP {r.status_code}")
        r.raise_for_status()
        result: dict[str, Any] = r.json()
        return result
