"""Dramatiq worker가 불러오는 actor 모듈 (bootstrap 계층: 어댑터와 유스케이스를 조립한다).

- process_item(job_id, step): 처리 파이프라인 실행
- 시작 시 reconciler 스레드: 멈춘 작업 재전송(1분 주기), 만료 업로드 정리
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
from functools import cache
from uuid import UUID

import dramatiq
import structlog

from dropmyinfo.adapters.inbound.http.context import utc_now
from dropmyinfo.adapters.inbound.http.logging import configure_logging
from dropmyinfo.adapters.inbound.http.secrets import read_internal_token
from dropmyinfo.adapters.inbound.worker.broker import broker
from dropmyinfo.adapters.outbound.ai.bridge_sync import BridgeSyncClient
from dropmyinfo.adapters.outbound.postgres.analysis_store import PgAnalysisStore
from dropmyinfo.adapters.outbound.postgres.job_store import PgJobStore, sync_engine
from dropmyinfo.adapters.outbound.redis.events import RedisEventNotifier
from dropmyinfo.adapters.outbound.redis.job_queue import DramatiqJobQueue
from dropmyinfo.application.analysis_runner import AnalysisRunner
from dropmyinfo.application.pipeline_runner import PipelineRunner, Reconciler
from dropmyinfo.bootstrap.settings import get_settings
from dropmyinfo.bootstrap.step_handlers import build_handlers

log = structlog.get_logger()
_ = broker


@cache
def analysis() -> tuple[AnalysisRunner, PgAnalysisStore, RedisEventNotifier]:
    settings = get_settings()
    engine = sync_engine(settings.sqlalchemy_url())
    store = PgAnalysisStore(engine)
    ai = BridgeSyncClient(
        os.environ.get("DMI_BRIDGE_URL", "http://chatgpt-bridge:8300"),
        read_internal_token(settings.config_dir),
    )
    return (
        AnalysisRunner(store, ai, DramatiqJobQueue(broker), utc_now),
        store,
        RedisEventNotifier(settings.redis_url),
    )


@cache
def runtime() -> tuple[PipelineRunner, Reconciler]:
    settings = get_settings()
    configure_logging("worker", settings.log_level, settings.data_dir / "logs")
    engine = sync_engine(settings.sqlalchemy_url())
    store = PgJobStore(engine)
    queue = DramatiqJobQueue(broker)
    events = RedisEventNotifier(settings.redis_url)
    runner = PipelineRunner(store, build_handlers(settings, engine), queue, events, utc_now)
    return runner, Reconciler(store, queue, utc_now)


@dramatiq.actor(actor_name="process_item", queue_name="default", max_retries=0, time_limit=60 * 60 * 1000)
def process_item(job_id: str, step: str) -> None:
    runner, _rec = runtime()
    if step == "analyze":
        # 자동 분석(ai_analyze): 동의·민감 자료 확인 뒤 ChatGPT로 보낸다 (Phase 28)
        analyzer, _store, events = analysis()
        result = analyzer.run(UUID(job_id))
        events.notify()
        log.info("analysis_processed", job_id=job_id, result=result)
        return
    result = runner.run(UUID(job_id), step)
    log.info("job_processed", job_id=job_id, step=step, result=result)
    if result in ("succeeded", "partial"):
        # 처리가 끝난 자료는 자동 분석이 켜져 있을 때만 분석 대기열에 넣는다 (FR-AI-009)
        try:
            _a, store, _e = analysis()
            analyze_job = store.schedule_after_job(UUID(job_id), utc_now())
            if analyze_job:
                DramatiqJobQueue(broker).enqueue(analyze_job, "analyze")
        except Exception as exc:  # 분석 예약 실패가 처리 결과를 바꾸지 않는다
            log.warning("analysis_schedule_failed", error_type=type(exc).__name__)


def _reconcile_loop(stop: threading.Event) -> None:
    from dropmyinfo.bootstrap.container import purge_expired_uploads

    while not stop.wait(60.0):
        try:
            _runner, rec = runtime()
            n = rec.run_once()
            if n:
                log.info("jobs_requeued", count=n)
            with contextlib.suppress(Exception):
                asyncio.run(purge_expired_uploads())
        except Exception as exc:  # reconciler는 worker를 멈추지 않는다
            log.warning("reconcile_failed", error_type=type(exc).__name__)


_stop = threading.Event()
threading.Thread(target=_reconcile_loop, args=(_stop,), daemon=True, name="dmi-reconciler").start()
