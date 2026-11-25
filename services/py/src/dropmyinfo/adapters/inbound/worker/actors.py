"""worker가 불러오는 actor 모음. 처리 단계 actor는 Phase 10에서 등록한다."""

from __future__ import annotations

from dropmyinfo.adapters.inbound.worker import broker as _broker  # noqa: F401  브로커 등록
