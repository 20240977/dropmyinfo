"""처리 상태 두 축과 6단계 매핑 (구현설계서 9.3)."""

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from dropmyinfo.domain.states import (
    PIPELINE,
    AiState,
    InboxFilter,
    InvalidTransition,
    allowed_targets,
    can_transition,
    inbox_states,
    settle_searchable,
    transition,
    ui_step,
    user_status,
)
from dropmyinfo.domain.states import ProcessingState as P


def test_happy_path_pipeline_is_allowed() -> None:
    path = [s for s in PIPELINE if s is not P.OCR_RUNNING]
    for a, b in itertools.pairwise(path):
        assert can_transition(a, b), (a, b)


def test_ocr_is_optional_step() -> None:
    assert can_transition(P.EXTRACTING, P.OCR_RUNNING)
    assert can_transition(P.OCR_RUNNING, P.NORMALIZING)
    assert can_transition(P.EXTRACTING, P.NORMALIZING)


@pytest.mark.parametrize(
    ("a", "b"),
    [(P.RECEIVED, P.READY), (P.READY, P.RECEIVED), (P.QUARANTINED, P.EXTRACTING), (P.STORED, P.SEARCHABLE)],
)
def test_forbidden_transitions(a: P, b: P) -> None:
    assert not can_transition(a, b)
    with pytest.raises(InvalidTransition):
        transition(a, b)


def test_embedding_failure_is_partial_success() -> None:
    assert can_transition(P.EMBEDDING, P.PARTIAL_READY)


def test_retry_resumes_from_failed_step_not_from_start() -> None:
    assert can_transition(P.RETRYABLE_FAILED, P.OCR_RUNNING)
    assert not can_transition(P.RETRYABLE_FAILED, P.RECEIVED)


def test_quarantine_is_terminal() -> None:
    assert allowed_targets(P.QUARANTINED) == frozenset()


@pytest.mark.parametrize(
    ("ai", "expected"),
    [
        (AiState.NOT_REQUESTED, P.READY),
        (AiState.READY, P.READY),
        (AiState.PENDING, P.SEARCHABLE),
        (AiState.LIMITED, P.SEARCHABLE),
    ],
)
def test_settle_searchable(ai: AiState, expected: P) -> None:
    assert settle_searchable(ai) is expected


@pytest.mark.parametrize(
    ("p", "ai", "failed", "step"),
    [
        (P.RECEIVED, AiState.NOT_REQUESTED, None, 0),
        (P.VALIDATING, AiState.NOT_REQUESTED, None, 0),
        (P.STORED, AiState.NOT_REQUESTED, None, 1),
        (P.EXTRACTING, AiState.NOT_REQUESTED, None, 2),
        (P.OCR_RUNNING, AiState.NOT_REQUESTED, None, 2),
        (P.NORMALIZING, AiState.NOT_REQUESTED, None, 2),
        (P.INDEXING_TEXT, AiState.NOT_REQUESTED, None, 3),
        (P.EMBEDDING, AiState.PENDING, None, 3),
        (P.SEARCHABLE, AiState.PENDING, None, 4),
        (P.SEARCHABLE, AiState.LIMITED, None, 4),
        (P.SEARCHABLE, AiState.NOT_REQUESTED, None, 5),
        (P.READY, AiState.READY, None, 5),
        (P.RETRYABLE_FAILED, AiState.NOT_REQUESTED, "ocr", 2),
        (P.RETRYABLE_FAILED, AiState.NOT_REQUESTED, "embed", 3),
        (P.RETRYABLE_FAILED, AiState.NOT_REQUESTED, "store", 1),
    ],
)
def test_ui_step_mapping(p: P, ai: AiState, failed: str | None, step: int) -> None:
    assert ui_step(p, ai, failed) == step


def test_user_status_messages() -> None:
    assert user_status(P.SEARCHABLE, AiState.PENDING) == "기본 검색 가능 · AI 정리 대기"
    assert user_status(P.READY, AiState.NOT_REQUESTED) == "검색 가능"
    assert user_status(P.OCR_RUNNING, AiState.NOT_REQUESTED) == "이미지 글자 읽는 중"


def test_inbox_filters_partition_states() -> None:
    groups = [inbox_states(f) for f in (InboxFilter.PROCESSING, InboxFilter.READY, InboxFilter.ATTENTION)]
    assert inbox_states(InboxFilter.ALL) is None
    union: set[P] = set()
    for g in groups:
        assert g is not None
        assert not (union & g)
        union |= g
    assert union == set(P)


@settings(max_examples=300)
@given(st.lists(st.integers(min_value=0, max_value=100), max_size=30), st.sampled_from(list(AiState)))
def test_random_walk_never_breaks_invariants(choices: list[int], ai: AiState) -> None:
    """허용 전이만 따라가면 언제나 유효한 6단계 번호와 상태 문구가 나온다."""
    state = P.RECEIVED
    for c in choices:
        targets = sorted(allowed_targets(state))
        if not targets:
            break
        state = transition(state, targets[c % len(targets)])
        assert 0 <= ui_step(state, ai, None) <= 5
        assert user_status(state, ai)
