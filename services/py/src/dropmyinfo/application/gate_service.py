"""게이트 유스케이스: 설치 표식·DB·원본 존재 여부를 모아 판정하고, 신규 설치 레코드를 만든다."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dropmyinfo.domain.gate import GateAction, GateDecision, GateState, decide_gate


class InstallationRepository(Protocol):
    async def get(self) -> tuple[str, bool] | None: ...

    async def create(self, installation_id: UUID, created_at: datetime) -> None: ...

    async def confirm(self, now: datetime) -> None: ...


@dataclass
class GateSnapshot:
    decision: GateDecision
    installation_id: str | None
    preflight: dict[str, Any] | None = None
    data_root: str | None = None
    checks: list[dict[str, Any]] = field(default_factory=list)


class GateService:
    def __init__(self, config_dir: Path, originals_dir: Path, repo: InstallationRepository) -> None:
        self._config_dir = config_dir
        self._originals_dir = originals_dir
        self._repo = repo

    def _read_json(self, name: str) -> dict[str, Any] | None:
        path = self._config_dir / name
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _originals_present(self) -> bool:
        if not self._originals_dir.is_dir():
            return False
        return any(p.is_file() for p in self._originals_dir.rglob("*") if ".tmp" not in p.parts)

    async def evaluate(self, now: datetime) -> GateSnapshot:
        install = self._read_json("install.json")
        install_id = str(install.get("installation_id")) if install else None
        row = await self._repo.get()
        decision = decide_gate(
            install_id,
            row[0] if row else None,
            row[1] if row else False,
            self._originals_present(),
        )
        if decision.action is GateAction.CREATE_INSTALLATION and install_id:
            await self._repo.create(UUID(install_id), now)
        pre = self._read_json("preflight.json")
        checks = pre.get("checks", []) if pre else []
        return GateSnapshot(
            decision=decision,
            installation_id=install_id,
            preflight=pre,
            data_root=pre.get("path") if pre else None,
            checks=checks if isinstance(checks, list) else [],
        )

    async def confirm(self, now: datetime) -> GateSnapshot:
        snap = await self.evaluate(now)
        if snap.decision.state is GateState.NEEDS_CONFIRMATION:
            await self._repo.confirm(now)
            snap = await self.evaluate(now)
        return snap
