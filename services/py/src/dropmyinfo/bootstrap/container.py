"""의존성 조립 (구현설계서 8.2). 어댑터를 만들어 AppContext에 넣는다."""

from __future__ import annotations

import os
from typing import Any
from uuid import UUID

from dropmyinfo.adapters.inbound.http.context import AppContext, utc_now
from dropmyinfo.adapters.inbound.http.secrets import JobSecrets, read_internal_token
from dropmyinfo.adapters.outbound.ai.bridge_client import BridgeClient
from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.adapters.outbound.embedding.client import HttpEmbeddingProvider
from dropmyinfo.adapters.outbound.filetype import MagicFileTypeDetector
from dropmyinfo.adapters.outbound.host_agent import HostAgentClient
from dropmyinfo.adapters.outbound.postgres.ai_repo import (
    PgAiRepository,
    PgAnalysisQueries,
    PgAnswerRepository,
)
from dropmyinfo.adapters.outbound.postgres.assistant_repo import PgAssistantRepository
from dropmyinfo.adapters.outbound.postgres.db import PgInstallationRepository, make_engine
from dropmyinfo.adapters.outbound.postgres.ingest_repo import PgIngestRepository
from dropmyinfo.adapters.outbound.postgres.item_edits import PgItemEditRepository
from dropmyinfo.adapters.outbound.postgres.item_queries import GraphQueries, ItemContentQueries, ItemQueries
from dropmyinfo.adapters.outbound.postgres.job_commands import PgJobCommands
from dropmyinfo.adapters.outbound.postgres.job_store import sync_engine
from dropmyinfo.adapters.outbound.postgres.read_models import ReadModels
from dropmyinfo.adapters.outbound.postgres.search_engine import SearchEngine, SearchFilters
from dropmyinfo.adapters.outbound.redis.job_queue import RecordingJobQueue
from dropmyinfo.application.ai_service import AiService
from dropmyinfo.application.answer_service import AnswerService
from dropmyinfo.application.assistant_service import AssistantService
from dropmyinfo.application.capture_service import CaptureService
from dropmyinfo.application.edit_service import EditService
from dropmyinfo.application.gate_service import GateService
from dropmyinfo.application.ports.ingest import JobQueue
from dropmyinfo.application.upload_service import UploadService
from dropmyinfo.bootstrap.settings import Settings


def make_job_queue(settings: Settings) -> JobQueue:
    from dropmyinfo.adapters.inbound.worker.broker import broker
    from dropmyinfo.adapters.outbound.redis.job_queue import DramatiqJobQueue

    return DramatiqJobQueue(broker)


def build_context(settings: Settings, job_queue: JobQueue | None = None) -> AppContext:
    engine = make_engine(settings.sqlalchemy_url())
    gate = GateService(settings.config_dir, settings.data_dir / "originals", PgInstallationRepository(engine))
    blobs = FileSystemBlobStore(settings.data_dir)
    ingest_repo = PgIngestRepository(engine)
    queue = job_queue or make_job_queue(settings)
    search_engine = SearchEngine(
        engine,
        HttpEmbeddingProvider(os.environ.get("DMI_EMBED_URL", "http://embedding:8200"), timeout_s=10.0),
        utc_now,
    )

    async def ask_search(question: str, scope: dict[str, Any]) -> Any:
        # 질문 범위(FR-RAG-001): 전체·필터 결과(형식)·연결 폴더·단일 자료
        filters = SearchFilters(
            clusters=tuple(scope.get("cluster") or ()) if scope.get("type") == "filter" else (),
            source_id=UUID(scope["source_id"])
            if scope.get("type") == "source" and scope.get("source_id")
            else None,
            item_ids=tuple(UUID(i) for i in scope.get("item_ids") or ())
            if scope.get("type") == "item"
            else (),
        )
        return await search_engine.search(question, filters, limit=20)

    async def plan_search(topic: str, limit: int) -> Any:
        return await search_engine.search(topic, None, limit=limit)

    bridge = BridgeClient(
        os.environ.get("DMI_BRIDGE_URL", "http://chatgpt-bridge:8300"),
        read_internal_token(settings.config_dir),
    )
    ai_service = AiService(bridge, PgAiRepository(engine), utc_now)
    capture = CaptureService(ingest_repo, blobs, queue, utc_now)
    uploads = UploadService(
        ingest_repo,
        blobs,
        queue,
        MagicFileTypeDetector(),
        settings.data_dir / "uploads",
        settings.max_file_bytes,
        utc_now,
    )
    hosts = tuple(settings.allowed_hosts)
    return AppContext(
        gate=gate,
        allowed_hosts=hosts,
        allowed_origins=tuple(f"http://{h}" for h in hosts),
        services={
            "engine": engine,
            "settings": settings,
            "read_models": ReadModels(engine),
            "blobs": blobs,
            "ingest_repo": ingest_repo,
            "uploads": uploads,
            "capture": capture,
            "job_queue": queue,
            "redis_url": settings.redis_url,
            "job_secrets": JobSecrets(),
            "item_queries": ItemQueries(engine, settings.data_dir / "previews"),
            "graph_queries": GraphQueries(engine),
            "host_agent": HostAgentClient(settings.config_dir),
            "sync_engine": sync_engine(settings.sqlalchemy_url()),
            "assistant": AssistantService(plan_search, PgAssistantRepository(engine), utc_now),
            "item_content": ItemContentQueries(engine),
            "edits": EditService(PgItemEditRepository(engine), blobs, queue, utc_now),
            "generative_ai": bridge,
            "ai": ai_service,
            "analysis": PgAnalysisQueries(engine),
            "search": search_engine,
            "answers": AnswerService(
                ask_search, PgAnswerRepository(engine), bridge, ai_service, utc_now, capture.create_note
            ),
            "job_commands": PgJobCommands(engine, queue),
            "internal_token": read_internal_token(settings.config_dir),
        },
    )


async def purge_expired_uploads() -> int:
    """만료(24시간)된 미완료 업로드 조각을 지운다. worker의 reconciler가 주기적으로 부른다."""
    from dropmyinfo.bootstrap.settings import get_settings

    settings = get_settings()
    engine = make_engine(settings.sqlalchemy_url())
    try:
        svc = UploadService(
            PgIngestRepository(engine),
            FileSystemBlobStore(settings.data_dir),
            RecordingJobQueue(),
            MagicFileTypeDetector(),
            settings.data_dir / "uploads",
            settings.max_file_bytes,
            utc_now,
        )
        return await svc.purge_expired()
    finally:
        await engine.dispose()
