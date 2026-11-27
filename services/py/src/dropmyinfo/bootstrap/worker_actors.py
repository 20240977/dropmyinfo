"""Dramatiq worker가 불러오는 actor 모듈 (bootstrap 계층: 어댑터와 유스케이스를 조립한다).

- process_item(job_id, step): 처리 파이프라인 실행
- 시작 시 reconciler 스레드: 멈춘 작업 재전송(1분 주기), 만료 업로드 정리
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
import time
from functools import cache
from uuid import UUID

import dramatiq
import structlog

from dropmyinfo.adapters.inbound.http.context import utc_now
from dropmyinfo.adapters.inbound.http.logging import configure_logging, purge_old_logs
from dropmyinfo.adapters.inbound.http.secrets import read_internal_token
from dropmyinfo.adapters.inbound.worker.broker import broker
from dropmyinfo.adapters.outbound.ai.bridge_sync import BridgeSyncClient
from dropmyinfo.adapters.outbound.postgres.analysis_store import PgAnalysisStore
from dropmyinfo.adapters.outbound.postgres.job_store import PgJobStore, sync_engine
from dropmyinfo.adapters.outbound.postgres.usage_store import USAGE_INSERT, usage_params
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
    t0 = time.monotonic()
    if step == "export":
        run_export(UUID(job_id))
        return
    if step in ("backup", "restore_validate", "integrity_check"):
        run_maintenance(UUID(job_id), step)
        return
    if maintenance_active():
        # 백업 중에는 처리를 잠시 미룬다(구현설계서 18.2). 백업이 끝나면 이어서 처리된다
        DramatiqJobQueue(broker).enqueue(UUID(job_id), step, delay_ms=15_000)
        return
    runner, _rec = runtime()
    if step == "analyze":
        # 자동 분석(ai_analyze): 동의·민감 자료 확인 뒤 ChatGPT로 보낸다 (Phase 28)
        analyzer, _store, events = analysis()
        result = analyzer.run(UUID(job_id))
        events.notify()
        log.info("analysis_processed", job_id=job_id, result=result)
        return
    result = runner.run(UUID(job_id), step)
    log.info(
        "job_processed",
        job_id=job_id,
        step=step,
        result=result,
        duration_ms=round((time.monotonic() - t0) * 1000),
    )
    if result in ("succeeded", "partial"):
        # 처리가 끝난 자료는 자동 분석이 켜져 있을 때만 분석 대기열에 넣는다 (FR-AI-009)
        try:
            _a, store, _e = analysis()
            analyze_job = store.schedule_after_job(UUID(job_id), utc_now())
            if analyze_job:
                DramatiqJobQueue(broker).enqueue(analyze_job, "analyze")
        except Exception as exc:  # 분석 예약 실패가 처리 결과를 바꾸지 않는다
            log.warning("analysis_schedule_failed", error_type=type(exc).__name__)


def run_export(job_id: UUID) -> None:
    """전체 내보내기 작업 (Phase 37, 구현설계서 7.6): backups/tmp/export_{job}.zip을 만들고 export.ready를 알린다."""
    import json

    from sqlalchemy import text

    from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
    from dropmyinfo.adapters.outbound.export_zip import build_export
    from dropmyinfo.adapters.outbound.postgres.job_store import _event

    settings = get_settings()
    engine = sync_engine(settings.sqlalchemy_url())
    events = RedisEventNotifier(settings.redis_url)
    dest = settings.data_dir / "backups" / "tmp" / f"export_{job_id}.zip"
    with engine.begin() as conn:
        claimed = conn.execute(
            text(
                "UPDATE jobs SET state = 'running', started_at = :now, attempt_count = attempt_count + 1 "
                "WHERE id = :id AND kind = 'export' AND state = 'queued'"
            ),
            {"id": job_id, "now": utc_now()},
        ).rowcount
    if claimed != 1:
        return  # 이미 처리했거나 취소한 작업

    def progress(done: int, total: int) -> None:
        if done % 20 == 0 or done == total:
            with engine.begin() as c:
                c.execute(
                    text("UPDATE jobs SET progress_current = :d, progress_total = :t, progress_unit = 'items', "
                         "heartbeat_at = :now WHERE id = :id"),
                    {"d": done, "t": total, "now": utc_now(), "id": job_id},
                )  # fmt: skip

    try:
        with engine.connect() as conn:
            result = build_export(
                conn, FileSystemBlobStore(settings.data_dir).path_of, dest, utc_now(), None, progress
            )
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = 'succeeded', finished_at = :now, result = CAST(:r AS jsonb) WHERE id = :id"
                ),
                {"now": utc_now(), "r": json.dumps(result), "id": job_id},
            )
            _event(conn, "export.ready", {"job_id": str(job_id), **result})
            conn.execute(
                USAGE_INSERT,
                usage_params(
                    "export_completed", {"items": result["item_count"], "bytes": result["bytes"]}, utc_now()
                ),
            )
        log.info("export_done", job_id=str(job_id), items=result["item_count"], bytes=result["bytes"])
    except Exception as exc:  # 실패는 작업 상태로 알린다
        dest.unlink(missing_ok=True)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = 'failed', finished_at = :now, error_code = 'EXPORT_FAILED', "
                    "user_error_message = '내보내기를 만들지 못했습니다. 저장 공간을 확인한 뒤 다시 시도하세요.' WHERE id = :id"
                ),
                {"now": utc_now(), "id": job_id},
            )
            _event(conn, "export.failed", {"job_id": str(job_id)})
        log.warning("export_failed", job_id=str(job_id), error_type=type(exc).__name__)
    events.notify()


def maintenance_active() -> bool:
    try:
        import redis

        r = redis.Redis.from_url(get_settings().redis_url, socket_timeout=0.5)
        try:
            return bool(r.exists("dmi:maintenance"))
        finally:
            r.close()
    except Exception:
        return False


def run_maintenance(job_id: UUID, step: str) -> None:
    """백업(쓰기 멈춤 → pg_dump → 원본 증분 → 매니페스트 → 재개)과 복원 검증 작업 (Phase 38, 구현설계서 18.2)."""
    import json

    from sqlalchemy import text

    from dropmyinfo.adapters.outbound.backup import create_backup, validate_backup, writes_paused
    from dropmyinfo.adapters.outbound.postgres.job_store import _event

    settings = get_settings()
    engine = sync_engine(settings.sqlalchemy_url())
    events = RedisEventNotifier(settings.redis_url)
    with engine.begin() as conn:
        row = conn.execute(
            text(
                "UPDATE jobs SET state = 'running', started_at = :now, attempt_count = attempt_count + 1 "
                "WHERE id = :id AND state = 'queued' RETURNING options"
            ),
            {"id": job_id, "now": utc_now()},
        ).first()
    if row is None:
        return
    options = row.options or {}

    def progress(done: int, total: int) -> None:
        if done % 50 == 0 or done == total:
            with engine.begin() as c:
                c.execute(
                    text(
                        "UPDATE jobs SET progress_current = :d, progress_total = :t, heartbeat_at = :now WHERE id = :id"
                    ),
                    {"d": done, "t": total, "now": utc_now(), "id": job_id},
                )

    try:
        if step == "integrity_check":
            from dropmyinfo.adapters.outbound.integrity import check_integrity

            with engine.connect() as c:
                result = check_integrity(c, settings.data_dir, utc_now(), progress)
        elif step == "backup":
            with writes_paused(settings.redis_url, "backup"):
                result = create_backup(
                    settings.sqlalchemy_url(), settings.data_dir, utc_now(), options.get("tag", ""), progress
                )
        else:
            result = validate_backup(
                settings.sqlalchemy_url(), settings.data_dir, str(options["name"]), utc_now()
            )
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = 'succeeded', finished_at = :now, result = CAST(:r AS jsonb) WHERE id = :id"
                ),
                {"now": utc_now(), "r": json.dumps(result, ensure_ascii=False, default=str), "id": job_id},
            )
            _event(conn, f"{step}.done", {"job_id": str(job_id)})
            if step == "restore_validate":
                conn.execute(
                    USAGE_INSERT,
                    usage_params(
                        "restore_completed",
                        {
                            "ok": bool(result.get("ok")),
                            "items": result.get("item_count") or result.get("items"),
                        },
                        utc_now(),
                    ),
                )
        log.info("maintenance_done", job_id=str(job_id), step=step)
    except Exception as exc:
        msg = {
            "backup": "백업을 만들지 못했습니다. 저장 공간을 확인한 뒤 다시 시도하세요.",
            "restore_validate": "복원 검증을 하지 못했습니다.",
        }.get(step, "무결성 검사를 하지 못했습니다.")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE jobs SET state = 'failed', finished_at = :now, error_code = :c, user_error_message = :m "
                    "WHERE id = :id"
                ),
                {"now": utc_now(), "c": step.upper() + "_FAILED", "m": msg, "id": job_id},
            )
            _event(conn, f"{step}.failed", {"job_id": str(job_id)})
        log.warning(
            "maintenance_failed",
            job_id=str(job_id),
            step=step,
            error_type=type(exc).__name__,
            error=str(exc)[:300],
        )
    events.notify()


def fail_stale_maintenance(stale_min: int = 30) -> int:
    """worker가 중간에 끊겨 '진행 중'으로 남은 관리 작업(내보내기·백업·검증·무결성)을 중단됨으로 정리한다."""
    from sqlalchemy import text

    engine = sync_engine(get_settings().sqlalchemy_url())
    with engine.begin() as conn:
        n = conn.execute(
            text(
                "UPDATE jobs SET state = 'failed', finished_at = now(), error_code = 'INTERRUPTED', "
                "user_error_message = '작업이 중간에 끊겼습니다. 다시 실행하세요.' "
                "WHERE kind IN ('export','backup','restore_validate','integrity_check') AND state = 'running' "
                "AND COALESCE(heartbeat_at, started_at) < now() - make_interval(mins => :m)"
            ),
            {"m": stale_min},
        ).rowcount
    return int(n or 0)


def schedule_weekly_integrity() -> UUID | None:
    """마지막 무결성 검사가 7일보다 오래됐으면 검사를 예약한다 (FR-STO-008 주간 자동 실행)."""
    import json
    import uuid

    from sqlalchemy import text

    engine = sync_engine(get_settings().sqlalchemy_url())
    with engine.begin() as conn:
        recent = conn.execute(
            text(
                "SELECT count(*) FROM jobs WHERE kind = 'integrity_check' "
                "AND (state IN ('queued','running') OR created_at > now() - interval '7 days')"
            )
        ).scalar()
        if recent:
            return None
        job_id = uuid.uuid4()
        conn.execute(
            text(
                "INSERT INTO jobs (id, kind, state, current_step, options, created_at) "
                "VALUES (:id, 'integrity_check', 'queued', 'integrity_check', CAST(:o AS jsonb), now())"
            ),
            {"id": job_id, "o": json.dumps({"trigger": "weekly"})},
        )
    DramatiqJobQueue(broker).enqueue(job_id, "integrity_check")
    return job_id


def purge_export_tmp(max_age_s: int = 24 * 3600) -> int:
    """내려받지 않은 내보내기 임시 ZIP을 하루 뒤 지운다(구현설계서 7.6)."""
    import time

    tmp = get_settings().data_dir / "backups" / "tmp"
    removed = 0
    if tmp.is_dir():
        for f in tmp.glob("*.zip"):
            if time.time() - f.stat().st_mtime > max_age_s:
                f.unlink(missing_ok=True)
                removed += 1
    return removed


def purge_usage_events() -> int:
    """사용 이벤트는 180일만 둔다(domain/usage.py)."""
    from datetime import timedelta

    from sqlalchemy import text

    from dropmyinfo.domain.usage import RETENTION_DAYS

    engine = sync_engine(get_settings().sqlalchemy_url())
    try:
        with engine.begin() as conn:
            r = conn.execute(
                text("DELETE FROM usage_events WHERE created_at < :cut"),
                {"cut": utc_now() - timedelta(days=RETENTION_DAYS)},
            )
            return int(r.rowcount or 0)
    finally:
        engine.dispose()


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
            with contextlib.suppress(Exception):
                purge_export_tmp()
            with contextlib.suppress(Exception):
                purge_old_logs(get_settings().data_dir / "logs")
            with contextlib.suppress(Exception):
                purge_usage_events()
            with contextlib.suppress(Exception):
                fail_stale_maintenance()
            with contextlib.suppress(Exception):
                schedule_weekly_integrity()
        except Exception as exc:  # reconciler는 worker를 멈추지 않는다
            log.warning("reconcile_failed", error_type=type(exc).__name__)


_stop = threading.Event()
threading.Thread(target=_reconcile_loop, args=(_stop,), daemon=True, name="dmi-reconciler").start()
