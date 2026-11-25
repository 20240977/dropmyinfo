"""처리 단계 처리기 조립. 형식별 처리기는 Phase 11~14에서 등록한다."""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import Engine

from dropmyinfo.application.ports.pipeline import StepHandler
from dropmyinfo.bootstrap.settings import Settings


def build_handlers(settings: Settings, engine: Engine) -> Mapping[str, StepHandler]:
    return {}
