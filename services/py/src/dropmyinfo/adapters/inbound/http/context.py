"""HTTP 어댑터가 쓰는 의존성 묶음. bootstrap이 조립해 create_app에 넘긴다."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from dropmyinfo.application.gate_service import GateService, GateSnapshot


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class AppContext:
    gate: GateService
    allowed_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]
    clock: Callable[[], datetime] = utc_now
    gate_snapshot: GateSnapshot | None = None
    services: dict[str, Any] = field(default_factory=dict)

    def service(self, name: str) -> Any:
        return self.services[name]
