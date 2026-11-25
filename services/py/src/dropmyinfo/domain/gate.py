"""최초 실행 게이트 판정 (구현설계서 6.3, LOC-010).

데이터가 있는데 DB가 비었거나, 다른 설치의 DB가 연결되면 신규 빈 시스템으로 시작하지 않고 멈춘다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class GateState(StrEnum):
    READY = "ready"
    NEEDS_CONFIRMATION = "needs_confirmation"
    BLOCKED = "blocked"


class GateAction(StrEnum):
    NONE = "none"
    CREATE_INSTALLATION = "create_installation"


@dataclass(frozen=True)
class GateDecision:
    state: GateState
    action: GateAction
    reason_code: str | None = None
    message: str | None = None


def decide_gate(
    install_id: str | None,
    db_install_id: str | None,
    db_confirmed: bool,
    originals_present: bool,
) -> GateDecision:
    if not install_id:
        return GateDecision(
            GateState.BLOCKED,
            GateAction.NONE,
            "INSTALL_MARKER_MISSING",
            "설치 정보가 없습니다. scripts\\start.ps1로 DropMyInfo를 시작하세요.",
        )
    if db_install_id is None:
        if originals_present:
            return GateDecision(
                GateState.BLOCKED,
                GateAction.NONE,
                "DATABASE_EMPTY_WITH_DATA",
                "저장된 원본은 있는데 데이터베이스가 비어 있습니다. 저장 위치 연결(mount) 오류일 수 있어 시작을 멈췄습니다.",
            )
        return GateDecision(GateState.NEEDS_CONFIRMATION, GateAction.CREATE_INSTALLATION)
    if db_install_id != install_id:
        return GateDecision(
            GateState.BLOCKED,
            GateAction.NONE,
            "INSTALLATION_MISMATCH",
            "다른 설치의 데이터베이스가 연결되었습니다. 데이터 루트 설정을 확인하세요.",
        )
    if not db_confirmed:
        return GateDecision(GateState.NEEDS_CONFIRMATION, GateAction.NONE)
    return GateDecision(GateState.READY, GateAction.NONE)
