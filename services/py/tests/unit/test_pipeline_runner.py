"""파이프라인 실행기: 단계 순서, OCR 생략, 실패 기록, 자동 재시도, 멱등, 취소 (Phase 10)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from dropmyinfo.adapters.outbound.redis.events import NullNotifier
from dropmyinfo.adapters.outbound.redis.job_queue import RecordingJobQueue
from dropmyinfo.application.pipeline_runner import PipelineRunner, Reconciler
from dropmyinfo.application.ports.pipeline import JobInfo, Outcome, StepContext, StepError, StepResult

NOW = datetime(2026, 11, 26, tzinfo=UTC)


class MemoryStore:
    def __init__(self, ai_state: str = "AI_NOT_REQUESTED", attempts: int = 0) -> None:
        self.job = JobInfo(
            id=uuid4(), item_id=uuid4(), version_id=uuid4(), kind="ingest", state="queued", current_step="extract",
            attempt_count=attempts, options={}, processing_state="STORED", ai_state=ai_state, item_kind="file",
            ext="PDF", mime="application/pdf", blob_sha256="a" * 64, original_name="a.pdf",
        )  # fmt: skip
        self.state = "queued"
        self.processing = "STORED"
        self.moves: list[tuple[str, str]] = []
        self.outputs: dict[tuple[UUID, str, str], dict[str, Any]] = {}
        self.failure: dict[str, Any] | None = None
        self.requeued = False
        self.cancel_after: str | None = None

    def claim(self, job_id: UUID, now: datetime, stale_before: datetime) -> JobInfo | None:
        if self.state != "queued":
            return None
        self.state = "running"
        # 실제 저장소처럼 점유할 때 시도 횟수를 늘린다
        from dataclasses import replace

        self.job = replace(self.job, attempt_count=self.job.attempt_count + 1)
        return self.job

    def heartbeat(self, job_id: UUID, now: datetime) -> None: ...

    def is_cancelled(self, job_id: UUID) -> bool:
        return self.cancel_after is not None and any(m[0] == self.cancel_after for m in self.moves)

    def step_done(self, version_id: UUID, step: str, pv: str) -> dict[str, Any] | None:
        return self.outputs.get((version_id, step, pv))

    def record_step(self, version_id: UUID, step: str, pv: str, out: dict[str, Any], now: datetime) -> None:
        self.outputs[(version_id, step, pv)] = out

    def move(
        self, job: JobInfo, *, step: str, processing_state: str, now: datetime, progress: Any = None
    ) -> None:
        self.moves.append((step, processing_state))
        self.processing = processing_state

    def finish(self, job: JobInfo, *, job_state: str, processing_state: str, now: datetime) -> None:
        self.state = job_state
        self.processing = processing_state

    def fail(self, job: JobInfo, **kw: Any) -> None:
        self.state = "failed"
        self.processing = kw["processing_state"]
        self.failure = kw

    def requeue(self, job_id: UUID) -> None:
        self.requeued = True
        self.state = "queued"

    def stale_jobs(self, now: datetime, rb: datetime, qb: datetime) -> list[tuple[UUID, str]]:
        return [(self.job.id, "ocr")]


def ok(**kw: Any) -> Any:
    calls: list[str] = []

    def handler(ctx: StepContext) -> StepResult:
        calls.append(ctx.step)
        return StepResult(**kw)

    handler.calls = calls  # type: ignore[attr-defined]
    return handler


def runner(
    store: MemoryStore, handlers: dict[str, Any], queue: RecordingJobQueue | None = None
) -> PipelineRunner:
    return PipelineRunner(
        store, handlers, queue or RecordingJobQueue(), NullNotifier(), lambda: NOW, heartbeat_every=60
    )


def test_happy_path_ends_ready_and_skips_ocr_display() -> None:
    store = MemoryStore()
    handlers = {s: ok() for s in ("extract", "normalize", "index_text", "embed")}
    handlers["ocr"] = ok(outcome=Outcome.SKIP)
    assert runner(store, handlers).run(store.job.id, "extract") == "succeeded"
    assert [m[1] for m in store.moves] == ["EXTRACTING", "NORMALIZING", "INDEXING_TEXT", "EMBEDDING"]
    assert store.processing == "READY"
    assert store.state == "succeeded"


def test_ai_pending_settles_searchable() -> None:
    store = MemoryStore(ai_state="AI_PENDING")
    runner(store, {"extract": ok()}).run(store.job.id, "extract")
    assert store.processing == "SEARCHABLE"


def test_ocr_shown_only_when_needed() -> None:
    store = MemoryStore()
    runner(store, {"extract": ok(), "ocr": ok()}).run(store.job.id, "extract")
    assert ("ocr", "OCR_RUNNING") in store.moves


def test_failure_records_step_and_auto_retries_once_for_ocr() -> None:
    store = MemoryStore(attempts=0)
    queue = RecordingJobQueue()

    def broken(ctx: StepContext) -> StepResult:
        raise StepError("OCR_FAILED", "이미지 글자를 읽지 못했습니다.", retryable=True)

    result = runner(store, {"extract": ok(), "ocr": broken}, queue).run(store.job.id, "extract")
    assert result == "failed"
    assert (
        store.failure is not None and store.failure["step"] == "ocr" and store.failure["code"] == "OCR_FAILED"
    )
    assert store.failure["processing_state"] == "RETRYABLE_FAILED"
    assert store.requeued and queue.items[0][1] == "ocr" and queue.items[0][2] == 60_000


def test_no_auto_retry_after_limit_and_permanent_failure() -> None:
    store = MemoryStore(attempts=1)
    queue = RecordingJobQueue()

    def corrupted(ctx: StepContext) -> StepResult:
        raise StepError("EXTRACT_CORRUPTED", "파일이 손상되었습니다.", retryable=False)

    runner(store, {"extract": corrupted}, queue).run(store.job.id, "extract")
    assert store.processing == "PERMANENT_FAILED"
    assert not queue.items


def test_crash_is_isolated_as_retryable() -> None:
    store = MemoryStore()

    def crash(ctx: StepContext) -> StepResult:
        raise RuntimeError("parser segfault")

    runner(store, {"extract": crash}).run(store.job.id, "extract")
    assert store.failure is not None and store.failure["code"] == "EXTRACT_CRASHED"


def test_retry_starts_from_failed_step_and_reuses_done_steps() -> None:
    store = MemoryStore()
    extract = ok()
    normalize = ok()
    store.outputs[(store.job.version_id, "extract", "v1")] = {"blocks": 3}
    runner(store, {"extract": extract, "normalize": normalize}).run(store.job.id, "extract")
    assert extract.calls == []  # 이미 끝난 단계는 다시 만들지 않는다
    assert normalize.calls == ["normalize"]


def test_terminal_outcomes() -> None:
    for outcome, state in [
        (Outcome.NEEDS_PASSWORD, "NEEDS_PASSWORD"),
        (Outcome.QUARANTINED, "QUARANTINED"),
    ]:
        store = MemoryStore()
        later = ok()
        runner(store, {"extract": ok(outcome=outcome), "normalize": later}).run(store.job.id, "extract")
        assert store.processing == state
        assert later.calls == []


def test_partial_outcome() -> None:
    store = MemoryStore()
    runner(store, {"extract": ok(outcome=Outcome.PARTIAL), "embed": ok()}).run(store.job.id, "extract")
    assert store.processing == "PARTIAL_READY"
    assert store.state == "partial"


def test_second_delivery_not_claimed() -> None:
    store = MemoryStore()
    r = runner(store, {"extract": ok()})
    r.run(store.job.id, "extract")
    assert r.run(store.job.id, "extract") == "not_claimed"


def test_cancel_stops_before_next_step() -> None:
    store = MemoryStore()
    store.cancel_after = "extract"
    normalize = ok()
    assert (
        runner(store, {"extract": ok(), "normalize": normalize}).run(store.job.id, "extract") == "cancelled"
    )
    assert normalize.calls == []


def test_reconciler_requeues_stale() -> None:
    store = MemoryStore()
    queue = RecordingJobQueue()
    assert Reconciler(store, queue, lambda: NOW).run_once() == 1
    assert queue.items[0][1] == "ocr"


def test_unsupported_still_indexes_metadata_then_ends_unsupported() -> None:
    store = MemoryStore()
    index = ok()
    result = runner(store, {"extract": ok(outcome=Outcome.UNSUPPORTED), "index_text": index}).run(
        store.job.id, "extract"
    )
    assert result == "unsupported"
    assert index.calls == ["index_text"]
    assert store.processing == "UNSUPPORTED"


def test_recorded_outcome_survives_retry() -> None:
    store = MemoryStore()
    store.outputs[(store.job.version_id, "extract", "v1")] = {"outcome": "partial"}
    runner(store, {"extract": ok(), "embed": ok()}).run(store.job.id, "extract")
    assert store.processing == "PARTIAL_READY"


def test_restart_mid_pipeline_keeps_earlier_partial_and_unsupported_outcomes() -> None:
    """재색인(index_text부터 시작)해도 앞 단계의 부분 성공·미지원 결과는 최종 상태에 남는다."""
    store = MemoryStore()
    store.outputs[(store.job.version_id, "extract", "v1")] = {"outcome": "partial"}
    handlers = {s: ok() for s in ("extract", "normalize", "index_text", "embed")}
    runner(store, handlers).run(store.job.id, "index_text")
    assert handlers["extract"].calls == []
    assert handlers["index_text"].calls == ["index_text"]
    assert store.processing == "PARTIAL_READY"

    store2 = MemoryStore()
    store2.outputs[(store2.job.version_id, "extract", "v1")] = {"outcome": "unsupported"}
    runner(store2, {s: ok() for s in ("extract", "index_text")}).run(store2.job.id, "index_text")
    assert store2.processing == "UNSUPPORTED"
