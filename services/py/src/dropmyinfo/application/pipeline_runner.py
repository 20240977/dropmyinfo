"""처리 파이프라인 실행기 (구현설계서 10.1, 10.6).

- 작업을 점유하고, 시작 단계부터 차례로 처리기(step handler)를 실행한다.
- 단계 산출물은 (버전, 단계, 처리기 버전) 단위로 한 번만 만든다 → 같은 메시지가 두 번 와도 안전.
- 실패하면 원본은 그대로 두고 실패 단계·오류 코드·재시도 가능 여부를 기록한다.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from uuid import UUID

from dropmyinfo.application.ports.ingest import JobQueue
from dropmyinfo.application.ports.pipeline import (
    EventNotifier,
    JobInfo,
    JobStore,
    Outcome,
    StepContext,
    StepError,
    StepHandler,
)
from dropmyinfo.domain.job import STEPS, ErrorCode, auto_retry_allowed, backoff_seconds
from dropmyinfo.domain.states import STEP_STATE, AiState, ProcessingState, settle_searchable

STALE_AFTER = timedelta(minutes=5)
HEARTBEAT_EVERY = 30.0

_TERMINAL_OUTCOME = {
    Outcome.NEEDS_PASSWORD: ProcessingState.NEEDS_PASSWORD,
    Outcome.QUARANTINED: ProcessingState.QUARANTINED,
}


class PipelineRunner:
    def __init__(
        self,
        store: JobStore,
        handlers: Mapping[str, StepHandler],
        queue: JobQueue,
        events: EventNotifier,
        clock: Callable[[], datetime],
        heartbeat_every: float = HEARTBEAT_EVERY,
    ) -> None:
        self._store = store
        self._handlers = handlers
        self._queue = queue
        self._events = events
        self._clock = clock
        self._heartbeat_every = heartbeat_every

    def run(self, job_id: UUID, start_step: str) -> str:
        now = self._clock()
        job = self._store.claim(job_id, now, now - STALE_AFTER)
        if job is None:
            return "not_claimed"  # 다른 worker가 처리 중이거나 이미 끝남
        stop = threading.Event()
        beat = threading.Thread(target=self._beat, args=(job_id, stop), daemon=True)
        beat.start()
        try:
            return self._run_steps(job, start_step if start_step in STEPS else job.current_step)
        finally:
            stop.set()
            self._events.notify()

    def _beat(self, job_id: UUID, stop: threading.Event) -> None:
        while not stop.wait(self._heartbeat_every):
            self._store.heartbeat(job_id, self._clock())

    def _run_steps(self, job: JobInfo, start: str) -> str:
        partial = False
        unsupported = False
        # 중간 단계부터 다시 시작해도(재시도·재색인) 앞 단계의 부분 성공·미지원 결과는 최종 상태에 반영한다
        for step in STEPS[: STEPS.index(start)]:
            handler = self._handlers.get(step)
            if handler is None:
                continue
            done = self._store.step_done(job.version_id, step, str(getattr(handler, "version", "v1")))
            if done is not None:
                prior = Outcome(done.get("outcome", Outcome.OK.value))
                partial = partial or prior is Outcome.PARTIAL
                unsupported = unsupported or prior is Outcome.UNSUPPORTED
        for step in STEPS[STEPS.index(start) :]:
            if self._store.is_cancelled(job.id):
                return "cancelled"
            handler = self._handlers.get(step)
            if handler is None:
                continue
            processing = STEP_STATE[step].value
            ctx = StepContext(job=job, step=step, options=job.options)
            # 진행 중인 단계를 먼저 표시한다 (OCR은 필요할 때만 표시)
            if step != "ocr":
                self._store.move(job, step=step, processing_state=processing, now=self._clock())
                self._events.notify()
            version = str(getattr(handler, "version", "v1"))
            done = self._store.step_done(job.version_id, step, version)
            if done is not None:
                # 이미 같은 처리기 버전으로 끝난 단계 → 재생성하지 않고 기록된 결과만 반영 (멱등)
                prior = Outcome(done.get("outcome", Outcome.OK.value))
                partial = partial or prior is Outcome.PARTIAL
                unsupported = unsupported or prior is Outcome.UNSUPPORTED
                continue
            t0 = time.monotonic()
            try:
                result = handler(ctx)
            except StepError as err:
                self._fail(job, step, processing, err.code, err.user_message, err.retryable)
                return "failed"
            except Exception:  # 처리기 크래시는 격리하고 재시도 가능으로 기록
                self._fail(
                    job, step, processing, ErrorCode.EXTRACT_CRASHED, "처리 중 문제가 생겼습니다.", True
                )
                return "failed"

            if result.outcome is Outcome.SKIP:
                continue
            if step == "ocr":
                self._store.move(job, step=step, processing_state=processing, now=self._clock())
            if result.outcome not in _TERMINAL_OUTCOME:
                # 암호 필요·격리 같은 중단 결과는 '끝난 단계'로 기록하지 않는다 → 비밀번호 입력 후 다시 실행
                self._store.record_step(
                    job.version_id,
                    step,
                    version,
                    # 단계별 처리 시간 지표(Phase 46): 시스템 상태 화면이 최근 평균을 보여 준다
                    {
                        **result.output_ref,
                        "outcome": result.outcome.value,
                        "duration_ms": round((time.monotonic() - t0) * 1000),
                    },
                    self._clock(),
                )
            if result.outcome in _TERMINAL_OUTCOME:
                self._store.finish(
                    job,
                    job_state="failed",
                    processing_state=_TERMINAL_OUTCOME[result.outcome].value,
                    now=self._clock(),
                )
                return result.outcome.value
            partial = partial or result.outcome is Outcome.PARTIAL
            unsupported = unsupported or result.outcome is Outcome.UNSUPPORTED
            self._events.notify()

        if unsupported:
            # 미지원 형식도 원본·파일명·경로 검색은 제공한다 (FR-ING-007). 이후 단계는 메타데이터만 색인.
            self._store.finish(
                job,
                job_state="succeeded",
                processing_state=ProcessingState.UNSUPPORTED.value,
                now=self._clock(),
            )
            return "unsupported"
        final = (
            ProcessingState.PARTIAL_READY.value if partial else settle_searchable(AiState(job.ai_state)).value
        )
        self._store.finish(
            job, job_state="partial" if partial else "succeeded", processing_state=final, now=self._clock()
        )
        return "partial" if partial else "succeeded"

    def _fail(
        self, job: JobInfo, step: str, processing: str, code: str, message: str, retryable: bool
    ) -> None:
        try:
            auto = retryable and auto_retry_allowed(ErrorCode(code), max(0, job.attempt_count - 1))
        except ValueError:
            auto = False
        state = ProcessingState.RETRYABLE_FAILED if retryable else ProcessingState.PERMANENT_FAILED
        self._store.fail(
            job,
            step=step,
            processing_state=state.value,
            code=code,
            user_message=message,
            retryable=retryable,
            now=self._clock(),
        )
        if auto:
            self._store.requeue(job.id)
            self._queue.enqueue(job.id, step, delay_ms=backoff_seconds(max(0, job.attempt_count - 1)) * 1000)


class Reconciler:
    """worker 재시작·메시지 유실 대비: 멈춘 작업을 다시 큐에 넣는다 (NFR-REL-002)."""

    def __init__(self, store: JobStore, queue: JobQueue, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._queue = queue
        self._clock = clock

    def run_once(self) -> int:
        now = self._clock()
        stale = self._store.stale_jobs(now, now - STALE_AFTER, now - timedelta(minutes=2))
        for job_id, step in stale:
            self._queue.enqueue(job_id, step)
        return len(stale)
