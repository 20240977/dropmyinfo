"""Dramatiq worker가 불러오는 actor 모듈 (bootstrap 계층: 어댑터와 유스케이스를 조립한다).

- process_item(job_id, step): 처리 파이프라인 실행
- 시작 시 reconciler 스레드: 멈춘 작업 재전송(1분 주기), 만료 업로드 정리
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from functools import cache
from uuid import UUID

import dramatiq
import structlog

from dropmyinfo.adapters.inbound.http.context import utc_now
from dropmyinfo.adapters.inbound.http.logging import configure_logging
from dropmyinfo.adapters.inbound.worker.broker import broker
from dropmyinfo.adapters.outbound.postgres.job_store import PgJobStore, sync_engine
from dropmyinfo.adapters.outbound.redis.events import RedisEventNotifier
from dropmyinfo.adapters.outbound.redis.job_queue import DramatiqJobQueue
from dropmyinfo.application.pipeline_runner import PipelineRunner, Reconciler
from dropmyinfo.bootstrap.settings import get_settings
from dropmyinfo.bootstrap.step_handlers import build_handlers

log = structlog.get_logger()
_ = broker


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
    result = runner.run(UUID(job_id), step)
    log.info("job_processed", job_id=job_id, step=step, result=result)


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
