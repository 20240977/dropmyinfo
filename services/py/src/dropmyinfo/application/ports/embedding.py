"""임베딩 제공자 포트 (Phase 20, D-IMP-08). 구현은 embedding 컨테이너 HTTP 클라이언트."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol


class EmbeddingUnavailable(Exception):
    """서비스가 꺼져 있거나 모델이 없음 → 재시도 가능, 키워드 검색은 계속 동작."""


class EmbeddingModelMissing(EmbeddingUnavailable):
    """서비스는 떠 있지만 모델이 설치되지 않음 → 의미 검색 없이 진행 (모델 설치 후 재색인으로 채운다)."""


@dataclass(frozen=True)
class Embeddings:
    model_version: str
    dim: int
    vectors: list[list[float]]


class EmbeddingProvider(Protocol):
    def model_version(self) -> str:
        """현재 모델 버전. 모델이 없거나 서비스가 꺼져 있으면 EmbeddingUnavailable."""
        ...

    def embed(self, texts: list[str], kind: Literal["passage", "query"] = "passage") -> Embeddings: ...
