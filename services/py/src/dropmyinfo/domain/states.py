"""자료 처리 상태 두 축과 사용자 6단계 매핑 (구현설계서 9.3, SRS 17장).

처리 축(ProcessingState)과 생성 AI 축(AiState)은 서로 독립이다. 검색 가능 시점과 AI 분석 완료 시점을 분리한다.
"""

from __future__ import annotations

from enum import StrEnum


class ProcessingState(StrEnum):
    RECEIVED = "RECEIVED"
    VALIDATING = "VALIDATING"
    STORED = "STORED"
    EXTRACTING = "EXTRACTING"
    OCR_RUNNING = "OCR_RUNNING"
    NORMALIZING = "NORMALIZING"
    INDEXING_TEXT = "INDEXING_TEXT"
    EMBEDDING = "EMBEDDING"
    SEARCHABLE = "SEARCHABLE"
    READY = "READY"
    PARTIAL_READY = "PARTIAL_READY"
    UNSUPPORTED = "UNSUPPORTED"
    NEEDS_PASSWORD = "NEEDS_PASSWORD"  # noqa: S105 - 상태 이름
    RETRYABLE_FAILED = "RETRYABLE_FAILED"
    PERMANENT_FAILED = "PERMANENT_FAILED"
    QUARANTINED = "QUARANTINED"


class AiState(StrEnum):
    NOT_REQUESTED = "AI_NOT_REQUESTED"
    PENDING = "AI_PENDING"
    RUNNING = "AI_RUNNING"
    READY = "AI_READY"
    LIMITED = "AI_LIMITED"
    FAILED = "AI_FAILED"


P = ProcessingState

# 정상 진행 순서
PIPELINE: tuple[ProcessingState, ...] = (
    P.RECEIVED, P.VALIDATING, P.STORED, P.EXTRACTING, P.OCR_RUNNING, P.NORMALIZING,
    P.INDEXING_TEXT, P.EMBEDDING, P.SEARCHABLE, P.READY,
)  # fmt: skip

IN_PROGRESS = frozenset(
    {
        P.RECEIVED,
        P.VALIDATING,
        P.STORED,
        P.EXTRACTING,
        P.OCR_RUNNING,
        P.NORMALIZING,
        P.INDEXING_TEXT,
        P.EMBEDDING,
    }
)
FAILED_STATES = frozenset({P.RETRYABLE_FAILED, P.PERMANENT_FAILED})
# 원본 열기와 기본(키워드) 검색이 가능한 상태
KEYWORD_SEARCHABLE = frozenset({P.EMBEDDING, P.SEARCHABLE, P.READY, P.PARTIAL_READY})
# 재처리(재분석·새 버전)로 다시 추출부터 시작할 수 있는 상태
REPROCESSABLE = frozenset({P.READY, P.SEARCHABLE, P.PARTIAL_READY, P.UNSUPPORTED, P.NEEDS_PASSWORD})

_FAILURE_TARGETS = frozenset({P.RETRYABLE_FAILED, P.PERMANENT_FAILED})

_TRANSITIONS: dict[ProcessingState, frozenset[ProcessingState]] = {
    P.RECEIVED: frozenset({P.VALIDATING}) | _FAILURE_TARGETS,
    P.VALIDATING: frozenset({P.STORED, P.QUARANTINED}) | _FAILURE_TARGETS,
    P.STORED: frozenset({P.EXTRACTING}) | _FAILURE_TARGETS,
    P.EXTRACTING: frozenset({P.OCR_RUNNING, P.NORMALIZING, P.NEEDS_PASSWORD, P.UNSUPPORTED})
    | _FAILURE_TARGETS,
    P.OCR_RUNNING: frozenset({P.NORMALIZING}) | _FAILURE_TARGETS,
    P.NORMALIZING: frozenset({P.INDEXING_TEXT}) | _FAILURE_TARGETS,
    P.INDEXING_TEXT: frozenset({P.EMBEDDING}) | _FAILURE_TARGETS,
    # 키워드 색인 성공 후 임베딩 실패는 부분 성공 (SRS 21.1)
    P.EMBEDDING: frozenset({P.SEARCHABLE, P.PARTIAL_READY}) | _FAILURE_TARGETS,
    P.SEARCHABLE: frozenset({P.READY, P.EXTRACTING, P.EMBEDDING}),
    P.READY: frozenset({P.EXTRACTING, P.EMBEDDING}),
    P.PARTIAL_READY: frozenset({P.EXTRACTING, P.OCR_RUNNING, P.EMBEDDING}),
    P.UNSUPPORTED: frozenset({P.EXTRACTING}),
    P.NEEDS_PASSWORD: frozenset({P.EXTRACTING}),
    # 재시도는 실패 단계부터 (retry_from_step)
    P.RETRYABLE_FAILED: frozenset(
        {P.VALIDATING, P.STORED, P.EXTRACTING, P.OCR_RUNNING, P.NORMALIZING, P.INDEXING_TEXT, P.EMBEDDING}
    ),
    P.PERMANENT_FAILED: frozenset({P.EXTRACTING}),  # 사용자가 다른 방법으로 명시적으로 재시도할 때만
    P.QUARANTINED: frozenset(),
}


class InvalidTransition(ValueError):
    def __init__(self, current: ProcessingState, target: ProcessingState) -> None:
        super().__init__(f"허용되지 않은 상태 전이: {current} → {target}")
        self.current = current
        self.target = target


def can_transition(current: ProcessingState, target: ProcessingState) -> bool:
    return target in _TRANSITIONS[current]


def transition(current: ProcessingState, target: ProcessingState) -> ProcessingState:
    if not can_transition(current, target):
        raise InvalidTransition(current, target)
    return target


def allowed_targets(current: ProcessingState) -> frozenset[ProcessingState]:
    return _TRANSITIONS[current]


def settle_searchable(ai: AiState) -> ProcessingState:
    """검색 색인이 끝난 자료의 최종 처리 상태: AI가 끝났거나 요청되지 않았으면 READY."""
    return P.READY if ai in (AiState.READY, AiState.NOT_REQUESTED) else P.SEARCHABLE


# ── 사용자 6단계 (작업 상태 화면 스테퍼) ─────────────────────────────

UI_STEP_LABELS: tuple[str, ...] = ("접수", "원본 저장", "내용 추출·OCR", "검색 색인", "요약·분류", "완료")

_STEP_OF: dict[ProcessingState, int] = {
    P.RECEIVED: 0,
    P.VALIDATING: 0,
    P.STORED: 1,
    P.EXTRACTING: 2,
    P.OCR_RUNNING: 2,
    P.NORMALIZING: 2,
    P.INDEXING_TEXT: 3,
    P.EMBEDDING: 3,
}

# 실패 단계 이름(작업의 failed_step) → 처리 상태
STEP_STATE: dict[str, ProcessingState] = {
    "validate": P.VALIDATING,
    "store": P.STORED,
    "extract": P.EXTRACTING,
    "ocr": P.OCR_RUNNING,
    "normalize": P.NORMALIZING,
    "index_text": P.INDEXING_TEXT,
    "embed": P.EMBEDDING,
}


def ui_step(processing: ProcessingState, ai: AiState, failed_step: str | None = None) -> int:
    """구현설계서 9.3 매핑표. 실패 상태는 실패한 단계 번호를 돌려준다."""
    if processing in FAILED_STATES or processing in (P.NEEDS_PASSWORD, P.QUARANTINED, P.UNSUPPORTED):
        if failed_step and failed_step in STEP_STATE:
            return _STEP_OF[STEP_STATE[failed_step]]
        if processing is P.QUARANTINED:
            return 0
        return 2
    if processing in _STEP_OF:
        return _STEP_OF[processing]
    if processing is P.READY:
        return 5
    if processing in (P.SEARCHABLE, P.PARTIAL_READY):
        return 5 if ai in (AiState.READY, AiState.NOT_REQUESTED) else 4
    raise AssertionError(processing)  # pragma: no cover


def user_status(processing: ProcessingState, ai: AiState) -> str:
    """목록·상세에 표시하는 사용자용 상태 문구 (PRD UI-4.4)."""
    labels = {
        P.RECEIVED: "접수됨",
        P.VALIDATING: "파일 확인 중",
        P.STORED: "원본 저장됨",
        P.EXTRACTING: "내용 읽는 중",
        P.OCR_RUNNING: "이미지 글자 읽는 중",
        P.NORMALIZING: "내용 정리 중",
        P.INDEXING_TEXT: "검색 준비 중",
        P.EMBEDDING: "기본 검색 가능 · 의미 검색 준비 중",
        P.PARTIAL_READY: "일부 분석 완료",
        P.UNSUPPORTED: "원본만 저장됨",
        P.NEEDS_PASSWORD: "암호가 필요함",
        P.RETRYABLE_FAILED: "처리 실패",
        P.PERMANENT_FAILED: "처리 실패",
        P.QUARANTINED: "안전 확인 필요",
    }
    if processing in labels:
        return labels[processing]
    ai_suffix = {
        AiState.NOT_REQUESTED: "",
        AiState.PENDING: " · AI 정리 대기",
        AiState.RUNNING: " · AI 정리 중",
        AiState.READY: "",
        AiState.LIMITED: " · AI 한도 대기",
        AiState.FAILED: " · AI 정리 실패",
    }[ai]
    if processing is P.READY:
        return "검색·AI 정리 완료" if ai is AiState.READY else "검색 가능"
    return "기본 검색 가능" + ai_suffix


class InboxFilter(StrEnum):
    ALL = "all"
    PROCESSING = "processing"
    READY = "ready"
    ATTENTION = "attention"


ATTENTION_STATES = frozenset(
    {P.PARTIAL_READY, P.RETRYABLE_FAILED, P.PERMANENT_FAILED, P.NEEDS_PASSWORD, P.QUARANTINED, P.UNSUPPORTED}
)


def inbox_states(f: InboxFilter) -> frozenset[ProcessingState] | None:
    """받은 자료함 필터 → 처리 상태 집합 (None = 전체)."""
    if f is InboxFilter.ALL:
        return None
    if f is InboxFilter.PROCESSING:
        return IN_PROGRESS
    if f is InboxFilter.READY:
        return frozenset({P.SEARCHABLE, P.READY})
    return ATTENTION_STATES
