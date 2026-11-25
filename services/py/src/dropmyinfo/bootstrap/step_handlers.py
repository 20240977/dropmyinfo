"""처리 단계 처리기 조립 (구현설계서 10.1)."""

from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import Engine

from dropmyinfo.adapters.inbound.worker.steps import ExtractStep
from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.adapters.outbound.extractors.defaults import default_registry
from dropmyinfo.adapters.outbound.extractors.isolation import IsolatedRunner
from dropmyinfo.application.ports.pipeline import StepHandler
from dropmyinfo.bootstrap.settings import Settings


def build_handlers(settings: Settings, engine: Engine) -> Mapping[str, StepHandler]:
    blobs = FileSystemBlobStore(settings.data_dir)
    runner = IsolatedRunner(workers=settings.worker_concurrency, timeout_s=120.0)
    return {
        "extract": ExtractStep(
            default_registry(),
            blobs,
            settings.data_dir / "normalized",
            settings.data_dir / "previews",
            runner,
        ),
    }
