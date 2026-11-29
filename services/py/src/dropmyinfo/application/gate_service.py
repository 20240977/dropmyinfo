"""게이트 유스케이스: 설치 표식·DB·원본 존재 여부를 모아 판정하고, 신규 설치 레코드를 만든다."""

from __future__ import annotations

import asyncio
import json
import os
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
        self._originals_seen = False  # 원본이 한 번 보이면 다시 훑지 않는다(앱을 켤 때마다 부른다)

    def _read_json(self, name: str) -> dict[str, Any] | None:
        path = self._config_dir / name
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _scan_originals(self) -> bool:
        # 깊이 우선으로 훑다가 첫 파일에서 멈춘다. rglob은 영구 삭제 뒤 남은 빈 폴더 수천 개를
        # 먼저 다 열어 Docker 볼륨(9p)에서 수 초가 걸렸다(2026-11-29, 화면이 늦게 뜸)
        if not self._originals_dir.is_dir():
            return False
        for _dir, dirs, files in os.walk(self._originals_dir):
            dirs[:] = [d for d in dirs if d != ".tmp"]
            if files:
                return True
        return False

    async def _originals_present(self) -> bool:
        if not self._originals_seen:
            self._originals_seen = await asyncio.to_thread(self._scan_originals)
        return self._originals_seen

    async def evaluate(self, now: datetime) -> GateSnapshot:
        install = self._read_json("install.json")
        install_id = str(install.get("installation_id")) if install else None
        row = await self._repo.get()
        decision = decide_gate(
            install_id,
            row[0] if row else None,
            row[1] if row else False,
            await self._originals_present(),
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
