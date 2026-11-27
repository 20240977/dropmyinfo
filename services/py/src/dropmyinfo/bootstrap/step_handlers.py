"""처리 단계 처리기 조립 (구현설계서 10.1)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from sqlalchemy import Engine

from dropmyinfo.adapters.inbound.http.context import utc_now
from dropmyinfo.adapters.inbound.http.secrets import read_internal_token
from dropmyinfo.adapters.inbound.worker.steps import (
    EmbedStep,
    ExtractRouter,
    ExtractStep,
    IndexTextStep,
    NormalizeStep,
    OcrStep,
    UrlExtractStep,
)
from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.adapters.outbound.embedding.client import HttpEmbeddingProvider
from dropmyinfo.adapters.outbound.extractors.defaults import default_registry
from dropmyinfo.adapters.outbound.extractors.isolation import IsolatedRunner
from dropmyinfo.adapters.outbound.ocr.client import OcrClient
from dropmyinfo.adapters.outbound.postgres.content_repo import PgContentRepository
from dropmyinfo.adapters.outbound.postgres.search_index import PgEmbeddingStore, PgSearchIndex
from dropmyinfo.adapters.outbound.secrets_client import SecretFetcher
from dropmyinfo.application.ports.pipeline import StepHandler
from dropmyinfo.bootstrap.settings import Settings


def build_handlers(settings: Settings, engine: Engine) -> Mapping[str, StepHandler]:
    blobs = FileSystemBlobStore(settings.data_dir)
    normalized = settings.data_dir / "normalized"
    return {
        "extract": ExtractRouter(
            ExtractStep(
                default_registry(),
                blobs,
                normalized,
                settings.data_dir / "previews",
                IsolatedRunner(workers=settings.worker_concurrency, timeout_s=120.0),
                SecretFetcher(
                    os.environ.get("DMI_API_INTERNAL_URL", "http://api:8000"),
                    read_internal_token(settings.config_dir),
                ),
            ),
            UrlExtractStep(blobs, normalized),
        ),
        "ocr": OcrStep(
            OcrClient(os.environ.get("DMI_OCR_URL", "http://ocr:8100"), timeout_s=settings.ocr_timeout_s),
            blobs,
            normalized,
            max_pages=int(os.environ.get("DMI_OCR_MAX_PAGES", "500")),
        ),
        "normalize": NormalizeStep(PgContentRepository(engine), normalized, utc_now),
        "index_text": IndexTextStep(PgContentRepository(engine), PgSearchIndex(engine), utc_now),
        "embed": EmbedStep(
            HttpEmbeddingProvider(os.environ.get("DMI_EMBED_URL", "http://embedding:8200")),
            PgEmbeddingStore(engine),
            batch=settings.embed_batch,
        ),
    }
