"""API 서버 진입점 (`dropmyinfo serve`)."""

from __future__ import annotations

import os

import uvicorn


def run_server() -> None:
    uvicorn.run(
        "dropmyinfo.adapters.inbound.http.app:create_app",
        factory=True,
        host=os.environ.get("DMI_API_HOST", "0.0.0.0"),  # noqa: S104 - 컨테이너 내부 전용, 호스트 공개는 web만
        port=int(os.environ.get("DMI_API_PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips="*",
        log_config=None,
    )
