"""처리 파이프라인 포트 (구현설계서 8.3, 10.1).

worker는 여러 스레드에서 동기로 동작하므로 이 포트들은 동기 인터페이스다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID


class Outcome(StrEnum):
    OK = "ok"  # 다음 단계로
    SKIP = "skip"  # 이 단계가 필요 없음 (예: OCR 불필요)
    PARTIAL = "partial"  # 일부 실패, 가능한 기능은 사용 (PARTIAL_READY)
    UNSUPPORTED = "unsupported"  # 원본만 보존
    NEEDS_PASSWORD = "needs_password"
    QUARANTINED = "quarantined"


@dataclass(frozen=True)
class StepResult:
    outcome: Outcome = Outcome.OK
    output_ref: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    processor_version: str = "v1"


class StepError(Exception):
    """처리 단계 실패. code는 domain.job.ErrorCode 값."""

    def __init__(self, code: str, user_message: str, retryable: bool = True) -> None:
        super().__init__(code)
        self.code = code
        self.user_message = user_message
        self.retryable = retryable


@dataclass(frozen=True)
class JobInfo:
    id: UUID
    item_id: UUID
    version_id: UUID
    kind: str
    state: str
    current_step: str
    attempt_count: int
    options: dict[str, Any]
    processing_state: str
    ai_state: str
    item_kind: str
    ext: str
    mime: str
    blob_sha256: str | None
    original_name: str


@dataclass(frozen=True)
class StepContext:
    job: JobInfo
    step: str
    options: dict[str, Any]


class StepHandler(Protocol):
    def __call__(self, ctx: StepContext) -> StepResult: ...


class JobStore(Protocol):
    def claim(self, job_id: UUID, now: datetime, stale_before: datetime) -> JobInfo | None: ...

    def heartbeat(self, job_id: UUID, now: datetime) -> None: ...

    def is_cancelled(self, job_id: UUID) -> bool: ...

    def step_done(self, version_id: UUID, step: str, processor_version: str) -> dict[str, Any] | None: ...

    def record_step(
        self, version_id: UUID, step: str, processor_version: str, output_ref: dict[str, Any], now: datetime
    ) -> None: ...

    def move(
        self,
        job: JobInfo,
        *,
        step: str,
        processing_state: str,
        now: datetime,
        progress: tuple[int, int, str] | None = None,
    ) -> None: ...

    def finish(self, job: JobInfo, *, job_state: str, processing_state: str, now: datetime) -> None: ...

    def fail(
        self,
        job: JobInfo,
        *,
        step: str,
        processing_state: str,
        code: str,
        user_message: str,
        retryable: bool,
        now: datetime,
    ) -> None: ...

    def requeue(self, job_id: UUID) -> None: ...

    def stale_jobs(
        self, now: datetime, running_before: datetime, queued_before: datetime
    ) -> list[tuple[UUID, str]]: ...


class EventNotifier(Protocol):
    def notify(self) -> None: ...
