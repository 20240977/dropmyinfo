"""embedding 컨테이너 HTTP 클라이언트."""

from __future__ import annotations

from typing import Literal

import httpx

from dropmyinfo.application.ports.embedding import EmbeddingModelMissing, Embeddings, EmbeddingUnavailable


class HttpEmbeddingProvider:
    def __init__(self, base_url: str, timeout_s: float = 120.0) -> None:
        self._url = base_url.rstrip("/")
        self._timeout = timeout_s

    def model_version(self) -> str:
        try:
            r = httpx.get(f"{self._url}/health", timeout=10.0)
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise EmbeddingUnavailable(str(exc)) from exc
        version = r.json().get("model_version")
        if not version:
            raise EmbeddingModelMissing("임베딩 모델이 없습니다.")
        return str(version)

    def embed(self, texts: list[str], kind: Literal["passage", "query"] = "passage") -> Embeddings:
        try:
            r = httpx.post(f"{self._url}/embed", json={"texts": texts, "kind": kind}, timeout=self._timeout)
        except httpx.HTTPError as exc:
            raise EmbeddingUnavailable(str(exc)) from exc
        if r.status_code >= 500:
            raise EmbeddingUnavailable(f"HTTP {r.status_code}")
        r.raise_for_status()
        body = r.json()
        vectors = body["vectors"]
        if len(vectors) != len(texts):
            raise EmbeddingUnavailable("벡터 수가 입력 수와 다릅니다.")
        return Embeddings(model_version=str(body["model_version"]), dim=int(body["dim"]), vectors=vectors)
