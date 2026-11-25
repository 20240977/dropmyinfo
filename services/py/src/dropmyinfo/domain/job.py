"""작업(Job) 상태와 재시도 규칙 (구현설계서 9.2 jobs, 10.6)."""

from __future__ import annotations

from enum import StrEnum


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobKind(StrEnum):
    INGEST = "ingest"
    REPROCESS = "reprocess"
    AI_ANALYZE = "ai_analyze"
    EXPORT = "export"
    BACKUP = "backup"
    RESTORE_VALIDATE = "restore_validate"
    REINDEX = "reindex"
    INTEGRITY_CHECK = "integrity_check"


# 처리 파이프라인 단계 순서 (worker actor 단위)
STEPS: tuple[str, ...] = ("validate", "store", "extract", "ocr", "normalize", "index_text", "embed")

_JOB_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.QUEUED: frozenset({JobState.RUNNING, JobState.CANCELLED}),
    JobState.RUNNING: frozenset(
        {JobState.SUCCEEDED, JobState.PARTIAL, JobState.FAILED, JobState.CANCELLED, JobState.QUEUED}
    ),
    JobState.FAILED: frozenset({JobState.QUEUED}),
    JobState.PARTIAL: frozenset({JobState.QUEUED}),
    JobState.CANCELLED: frozenset({JobState.QUEUED}),
    JobState.SUCCEEDED: frozenset(),
}

TERMINAL = frozenset({JobState.SUCCEEDED, JobState.PARTIAL, JobState.FAILED, JobState.CANCELLED})


def can_job_transition(current: JobState, target: JobState) -> bool:
    return target in _JOB_TRANSITIONS[current]


def steps_from(step: str) -> tuple[str, ...]:
    """재시도는 실패 단계부터 이후 단계만 다시 실행한다 (AC-13)."""
    if step not in STEPS:
        raise ValueError(f"알 수 없는 단계: {step}")
    return STEPS[STEPS.index(step) :]


class ErrorCode(StrEnum):
    UPLOAD_TOO_LARGE = "UPLOAD_TOO_LARGE"
    UPLOAD_HASH_MISMATCH = "UPLOAD_HASH_MISMATCH"
    EXTRACT_CORRUPTED = "EXTRACT_CORRUPTED"
    EXTRACT_ENCRYPTED = "EXTRACT_ENCRYPTED"
    EXTRACT_CRASHED = "EXTRACT_CRASHED"
    OCR_FAILED = "OCR_FAILED"
    OCR_LOW_CONFIDENCE = "OCR_LOW_CONFIDENCE"
    EMBED_UNAVAILABLE = "EMBED_UNAVAILABLE"
    URL_BLOCKED_PRIVATE = "URL_BLOCKED_PRIVATE"
    URL_FETCH_FAILED = "URL_FETCH_FAILED"
    STORAGE_FULL = "STORAGE_FULL"
    QUARANTINED = "QUARANTINED"
    AI_NOT_CONNECTED = "AI_NOT_CONNECTED"
    AI_LIMITED = "AI_LIMITED"


# 자동 재시도 정책 (구현설계서 10.6): (자동 재시도 횟수, 사용자 재시도 가능)
RETRY_POLICY: dict[ErrorCode, tuple[int, bool]] = {
    ErrorCode.OCR_FAILED: (1, True),
    ErrorCode.OCR_LOW_CONFIDENCE: (1, True),
    ErrorCode.EXTRACT_CRASHED: (1, True),
    ErrorCode.EXTRACT_CORRUPTED: (0, True),
    ErrorCode.EXTRACT_ENCRYPTED: (0, True),
    ErrorCode.EMBED_UNAVAILABLE: (5, True),
    ErrorCode.STORAGE_FULL: (0, True),
    ErrorCode.URL_FETCH_FAILED: (2, True),
    ErrorCode.URL_BLOCKED_PRIVATE: (0, False),
    ErrorCode.QUARANTINED: (0, False),
}


def auto_retry_allowed(code: ErrorCode, attempt_count: int) -> bool:
    limit, _ = RETRY_POLICY.get(code, (0, True))
    return attempt_count < limit


def backoff_seconds(attempt: int) -> int:
    """지수 백오프: 1분, 2분, 4분, 8분, 16분 (임베딩 등 일시 오류)."""
    return int(60 * (2 ** max(0, min(attempt, 4))))
