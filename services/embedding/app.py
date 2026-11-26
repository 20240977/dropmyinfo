"""임베딩 HTTP 서비스 (구현설계서 D-IMP-08, Phase 20).

POST /embed  {"texts": [...], "kind": "passage"|"query"}
  → {"model_version": "...", "dim": 768, "vectors": [[...], ...]}
GET  /health → 항상 200, model_version이 null이면 모델 없음 (/embed는 503, 키워드 검색은 계속 동작)

- e5 계열 규칙: 문서는 "passage: ", 질의는 "query: " 접두. 이미 접두가 있으면 그대로 둔다.
- 벡터는 정규화(코사인 유사도용)해서 돌려준다.
- 모델 버전 = 폴더 이름 + manifest.json의 커밋 앞 12자리 → 데이터에 기록해 모델 교체 시 구분한다.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

MODEL_DIR = Path(os.environ.get("DMI_EMBED_MODEL_DIR", "/models/multilingual-e5-base"))
MAX_BATCH = 64
MAX_CHARS = 4000

app = FastAPI(title="DropMyInfo embedding", docs_url=None, redoc_url=None)
_lock = threading.Lock()
# 질문(query) 임베딩을 먼저 처리한다: 문서(passage)는 작은 묶음으로 나눠 계산하고, 묶음 사이에 질문이 기다리면 양보한다
_infer = threading.Lock()
_cv = threading.Condition()
_pending_queries = 0
PASSAGE_SLICE = 8
_model = None
_version: str | None = None


def model_version() -> str | None:
    manifest = MODEL_DIR / "manifest.json"
    if not manifest.is_file():
        return None
    rev = json.loads(manifest.read_text("utf-8")).get("revision", "unknown")
    return f"{MODEL_DIR.name}@{str(rev)[:12]}"


def load():
    global _model, _version
    with _lock:
        if _model is None:
            version = model_version()
            if version is None:
                raise HTTPException(503, "임베딩 모델이 없습니다. scripts/fetch_models.py로 받으세요.")
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(str(MODEL_DIR), device="cpu", local_files_only=True)
            _version = version
    return _model


class EmbedIn(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=MAX_BATCH)
    kind: Literal["passage", "query"] = "passage"


@app.get("/health")
def health() -> dict[str, object]:
    """컨테이너 생존 확인. 모델이 없어도 200 (앱 기동을 막지 않는다). 모델 유무는 model_version으로 알린다."""
    return {"status": "ok", "model_version": model_version(), "loaded": _model is not None}


@app.post("/embed")
def embed(body: EmbedIn) -> dict[str, object]:
    global _pending_queries
    model = load()
    prefix = f"{body.kind}: "
    texts = [t[:MAX_CHARS] if t.startswith(("passage: ", "query: ")) else prefix + t[:MAX_CHARS] for t in body.texts]
    if body.kind == "query":
        with _cv:
            _pending_queries += 1
        try:
            with _infer:
                vectors = model.encode(texts, batch_size=len(texts), normalize_embeddings=True, convert_to_numpy=True)
        finally:
            with _cv:
                _pending_queries -= 1
                _cv.notify_all()
    else:
        import numpy as np

        parts = []
        for i in range(0, len(texts), PASSAGE_SLICE):
            with _cv:
                _cv.wait_for(lambda: _pending_queries == 0, timeout=30)
            with _infer:
                parts.append(
                    model.encode(texts[i : i + PASSAGE_SLICE], batch_size=PASSAGE_SLICE, normalize_embeddings=True, convert_to_numpy=True)
                )
        vectors = np.vstack(parts)
    return {
        "model_version": _version,
        "dim": int(vectors.shape[1]),
        "vectors": [[round(float(x), 6) for x in v] for v in vectors],
    }
