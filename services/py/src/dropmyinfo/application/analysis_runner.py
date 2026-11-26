"""자동 분석 실행기 (Phase 28, worker 동기).

- 동의 확인: 자동 분석은 설정이 켜져 있을 때만, 재분석은 사용자가 확인한 요청만. 허용하지 않은 민감 자료는 보내지 않는다.
- 결과는 AI 값(ai_title·AI 태그·영역)만 바꾼다. 사용자 제목·사용자 태그는 건드리지 않는다(FR-AI-006).
- 스키마에 맞지 않는 출력은 한 번 더 요청하고, 그래도 안 되면 AI_FAILED.
- 한도(AI_LIMITED)는 AI 상태만 '한도 대기'로 두고 나중에 다시 시도한다. 업로드·검색은 영향이 없다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from dropmyinfo.application.ports.ai import AiError
from dropmyinfo.domain.analysis import SCHEMA, Analysis, build_prompt, clean_result

LIMIT_RETRY_MS = 30 * 60 * 1000
UNAVAILABLE_RETRY_MS = 5 * 60 * 1000


@dataclass(frozen=True)
class AnalysisJob:
    job_id: UUID
    item_id: UUID
    version_id: UUID
    purpose: str  # background_analysis | reanalysis
    confirmed: bool
    title: str
    filename: str
    sensitivity: str
    chunks: list[tuple[UUID, str]]


class AnalysisStore(Protocol):
    def claim(self, job_id: UUID, now: datetime) -> AnalysisJob | None: ...

    def background_enabled(self) -> bool: ...

    def set_ai_state(self, item_id: UUID, state: str, now: datetime) -> None: ...

    def finish(self, job_id: UUID, state: str, message: str | None, now: datetime) -> None: ...

    def requeue(self, job_id: UUID, delay_ms: int, now: datetime) -> None: ...

    def save(self, job: AnalysisJob, result: Analysis, model: str | None, now: datetime) -> None: ...

    def record_transmission(
        self,
        job: AnalysisJob,
        chunk_count: int,
        char_count: int,
        model: str | None,
        outcome: str,
        now: datetime,
    ) -> None: ...


class SyncGenerativeAI(Protocol):
    def generate(
        self, instructions: str, input_text: str, json_schema: dict[str, Any] | None
    ) -> dict[str, Any]: ...


class Enqueue(Protocol):
    def enqueue(self, job_id: UUID, step: str, delay_ms: int = 0) -> None: ...


class AnalysisRunner:
    def __init__(
        self, store: AnalysisStore, ai: SyncGenerativeAI, queue: Enqueue, clock: Callable[[], datetime]
    ) -> None:
        self._store = store
        self._ai = ai
        self._queue = queue
        self._clock = clock

    def run(self, job_id: UUID) -> str:
        job = self._store.claim(job_id, self._clock())
        if job is None:
            return "not_claimed"
        if job.purpose == "background_analysis" and not self._store.background_enabled():
            self._store.set_ai_state(job.item_id, "AI_NOT_REQUESTED", self._clock())
            self._store.finish(
                job.job_id, "cancelled", "자동 분석이 꺼져 있어 보내지 않았습니다.", self._clock()
            )
            return "no_consent"
        if job.purpose != "background_analysis" and not job.confirmed:
            self._store.finish(job.job_id, "cancelled", "전송 확인이 없어 보내지 않았습니다.", self._clock())
            return "no_consent"
        if job.sensitivity == "sensitive":
            self._store.set_ai_state(job.item_id, "AI_NOT_REQUESTED", self._clock())
            self._store.finish(
                job.job_id, "cancelled", "민감 정보가 있을 수 있어 보내지 않았습니다.", self._clock()
            )
            return "sensitive"

        prompt = build_prompt(job.title, job.filename, job.chunks)
        self._store.set_ai_state(job.item_id, "AI_RUNNING", self._clock())
        result: dict[str, Any] | None = None
        try:
            for _attempt in range(2):  # 스키마 위반 출력은 한 번 더 요청
                try:
                    result = self._ai.generate(prompt.instructions, prompt.text, SCHEMA)
                    break
                except AiError as err:
                    if err.code != "AI_BAD_OUTPUT":
                        raise
        except AiError as err:
            return self._on_error(job, prompt.chunk_ids, prompt.char_count, err)
        if result is None or not isinstance(result.get("json"), dict):
            self._store.record_transmission(
                job, len(prompt.chunk_ids), prompt.char_count, None, "bad_output", self._clock()
            )
            self._store.set_ai_state(job.item_id, "AI_FAILED", self._clock())
            self._store.finish(
                job.job_id, "failed", "AI 응답 형식이 올바르지 않아 저장하지 않았습니다.", self._clock()
            )
            return "bad_output"
        model = result.get("model")
        analysis = clean_result(result["json"], prompt.labels)
        self._store.record_transmission(
            job, len(prompt.chunk_ids), prompt.char_count, model, "ok", self._clock()
        )
        self._store.save(job, analysis, model, self._clock())
        return "succeeded"

    def _on_error(self, job: AnalysisJob, chunk_ids: list[UUID], chars: int, err: AiError) -> str:
        now = self._clock()
        if err.code == "AI_LIMITED":
            self._store.record_transmission(job, len(chunk_ids), chars, None, "limited", now)
            self._store.set_ai_state(job.item_id, "AI_LIMITED", now)
            self._store.requeue(job.job_id, LIMIT_RETRY_MS, now)
            self._queue.enqueue(job.job_id, "analyze", delay_ms=LIMIT_RETRY_MS)
            return "limited"
        if err.code in ("AI_NOT_CONNECTED", "AI_REAUTH_REQUIRED", "AI_NO_PLAN_ACCESS"):
            # 연결이 돌아오면 다시 요청할 수 있도록 '대기'로 둔다 (실패로 보이지 않게)
            self._store.set_ai_state(job.item_id, "AI_PENDING", now)
            self._store.finish(job.job_id, "cancelled", err.message, now)
            return "not_connected"
        if err.retryable:
            self._store.set_ai_state(job.item_id, "AI_PENDING", now)
            self._store.requeue(job.job_id, UNAVAILABLE_RETRY_MS, now)
            self._queue.enqueue(job.job_id, "analyze", delay_ms=UNAVAILABLE_RETRY_MS)
            return "retry_later"
        self._store.record_transmission(job, len(chunk_ids), chars, None, "error", now)
        self._store.set_ai_state(job.item_id, "AI_FAILED", now)
        self._store.finish(job.job_id, "failed", err.message, now)
        return "failed"
