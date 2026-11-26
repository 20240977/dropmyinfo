"""embed 단계 (Phase 20): 배치 임베딩, 모델 버전 기록, 서비스 장애·모델 미설치 처리."""

from __future__ import annotations

from typing import Literal
from uuid import UUID, uuid4

import pytest

from dropmyinfo.adapters.inbound.worker.steps import EMBED_DIM, EmbedStep
from dropmyinfo.application.ports.embedding import EmbeddingModelMissing, Embeddings, EmbeddingUnavailable
from dropmyinfo.application.ports.pipeline import JobInfo, Outcome, StepContext, StepError
from dropmyinfo.domain.job import ErrorCode, auto_retry_allowed, backoff_seconds

MODEL = "multilingual-e5-base@abc123def456"


def job() -> JobInfo:
    return JobInfo(
        id=uuid4(), item_id=uuid4(), version_id=uuid4(), kind="ingest", state="running", current_step="embed",
        attempt_count=1, options={}, processing_state="EMBEDDING", ai_state="AI_NOT_REQUESTED", item_kind="file",
        ext="TXT", mime="", blob_sha256="0" * 64, original_name="a.txt",
    )  # fmt: skip


class FakeProvider:
    def __init__(self, *, missing: bool = False, down_after: int | None = None) -> None:
        self.calls: list[list[str]] = []
        self.missing = missing
        self.down_after = down_after

    def model_version(self) -> str:
        if self.missing:
            raise EmbeddingModelMissing("no model")
        return MODEL

    def embed(self, texts: list[str], kind: Literal["passage", "query"] = "passage") -> Embeddings:
        if self.down_after is not None and len(self.calls) >= self.down_after:
            raise EmbeddingUnavailable("down")
        self.calls.append(texts)
        return Embeddings(MODEL, EMBED_DIM, [[0.1] * EMBED_DIM for _ in texts])


class FakeStore:
    def __init__(self, n: int) -> None:
        self.chunks = [(uuid4(), f"passage: 문서 > 청크 {i}") for i in range(n)]
        self.saved: dict[UUID, str] = {}

    def pending_chunks(self, version_id: UUID, model_version: str) -> list[tuple[UUID, str]]:
        return [(c, t) for c, t in self.chunks if self.saved.get(c) != model_version]

    def save(self, model_version: str, pairs: list[tuple[UUID, list[float]]]) -> None:
        for cid, vec in pairs:
            assert len(vec) == EMBED_DIM
            self.saved[cid] = model_version


def test_batches_of_32_and_records_model_version() -> None:
    provider, store = FakeProvider(), FakeStore(70)
    res = EmbedStep(provider, store, batch=32)(StepContext(job(), "embed", {}))
    assert res.outcome is Outcome.OK
    assert [len(c) for c in provider.calls] == [32, 32, 6]
    assert set(store.saved.values()) == {MODEL}
    assert res.output_ref == {"embedded": 70, "model_version": MODEL}
    # 다시 실행하면 이미 만든 청크는 건너뛴다 (멱등)
    assert EmbedStep(provider, store)(StepContext(job(), "embed", {})).outcome is Outcome.SKIP


def test_service_down_is_retryable_and_resumes_where_it_stopped() -> None:
    provider, store = FakeProvider(down_after=1), FakeStore(70)
    with pytest.raises(StepError) as err:
        EmbedStep(provider, store, batch=32)(StepContext(job(), "embed", {}))
    assert err.value.code == "EMBED_UNAVAILABLE" and err.value.retryable
    assert len(store.saved) == 32  # 앞 배치는 저장됨
    provider.down_after = None
    EmbedStep(provider, store, batch=32)(StepContext(job(), "embed", {}))
    assert len(store.saved) == 70
    # 자동 재시도는 5회까지, 1분→16분 지수 백오프
    assert [auto_retry_allowed(ErrorCode.EMBED_UNAVAILABLE, a) for a in range(6)] == [True] * 5 + [False]
    assert [backoff_seconds(a) for a in range(5)] == [60, 120, 240, 480, 960]


def test_missing_model_skips_without_failing() -> None:
    res = EmbedStep(FakeProvider(missing=True), FakeStore(3))(StepContext(job(), "embed", {}))
    assert res.outcome is Outcome.SKIP
    assert res.warnings
