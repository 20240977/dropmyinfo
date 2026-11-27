"""비서 카드용 API (Phase 36, 구현설계서 13.2, FR-AST-006·007, UI-11.6).

- GET /storage/analysis: 자료 수·원본 합계·데이터 루트 여유 공간
- GET /storage/duplicates: 이름·크기가 같은 '후보'와 같은 sha256이 두 곳 이상인 '확정 중복'을 나눠 보인다. 삭제 기능 없음
- POST /diagnostics/analyze: 오류 로그 규칙 분석. 입력은 저장·로그하지 않는다(요청 로그 필터가 body를 가린다)
- GET /system/status: 서비스(DB·큐·임베딩·OCR·Tika) 상태와 측정 시각. CPU·RAM 사용률은 로컬 에이전트가 없어 null
- GET /system/capabilities: 비서가 허용하는 작업 목록과 권한 정책, 완료한 정리 명령 수
"""

from __future__ import annotations

import asyncio
import os
import shutil
from datetime import timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from dropmyinfo.domain.diagnostics import MAX_INPUT, analyze_error

router = APIRouter(prefix="/api/v1")

ALLOWED_OPERATIONS = [
    {"key": "search_files", "label": "파일 검색", "effect": "읽기"},
    {"key": "summarize_items", "label": "문서 요약", "effect": "읽기(ChatGPT 연결 시 전송 확인 후)"},
    {"key": "copy_files", "label": "파일 복사", "effect": "사용자가 고른 폴더에 복사본만 쓰기"},
    {"key": "create_folder", "label": "폴더 만들기", "effect": "복사할 새 폴더 하나"},
    {"key": "read_metrics", "label": "상태 확인", "effect": "읽기"},
    {"key": "analyze_error", "label": "오류 분석", "effect": "읽기(입력 저장 안 함)"},
]


def _engine(request: Request) -> Any:
    return request.app.state.ctx.service("engine")


@router.get("/storage/analysis")
async def storage_analysis(request: Request) -> dict[str, Any]:
    settings = request.app.state.ctx.service("settings")
    async with _engine(request).connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT count(*) AS n, COALESCE(sum(b.size_bytes), 0) AS bytes FROM items i "
                    "JOIN item_versions v ON v.id = i.current_version_id LEFT JOIN blobs b ON b.sha256 = v.blob_sha256 "
                    "WHERE i.deleted_at IS NULL"
                )
            )
        ).one()
        stored = (await conn.execute(text("SELECT COALESCE(sum(size_bytes), 0) FROM blobs"))).scalar()
    free: int | None = None
    total: int | None = None
    try:
        # /data 자체는 Docker 가상 디스크라 실제 PC 드라이브가 아니다. PC 폴더가 연결된 originals에서 잰다
        du = shutil.disk_usage(settings.data_dir / "originals")
        free, total = du.free, du.total
    except OSError:
        pass  # 여유 공간을 읽지 못하면 null로 보인다
    return {
        "item_count": int(row.n),
        "original_bytes": int(row.bytes),
        "stored_bytes": int(stored or 0),  # 중복 제거 후 실제 보관 크기
        "data_root_free_bytes": free,
        "data_root_total_bytes": total,
    }


@router.get("/storage/duplicates")
async def storage_duplicates(request: Request) -> dict[str, Any]:
    async with _engine(request).connect() as conn:
        confirmed = await conn.execute(
            text(
                """
                WITH loc AS (
                  SELECT v.blob_sha256 AS sha, i.id AS item_id, i.display_title AS title,
                         COALESCE(v.relative_path, v.original_name) AS path, b.size_bytes
                  FROM items i JOIN item_versions v ON v.id = i.current_version_id
                  JOIN blobs b ON b.sha256 = v.blob_sha256 WHERE i.deleted_at IS NULL
                  UNION ALL
                  SELECT v.blob_sha256, i.id, i.display_title, s.relative_path, b.size_bytes
                  FROM item_sources s JOIN items i ON i.id = s.item_id AND i.deleted_at IS NULL
                  JOIN item_versions v ON v.id = i.current_version_id JOIN blobs b ON b.sha256 = v.blob_sha256
                  WHERE s.missing_at IS NULL
                )
                SELECT sha, max(size_bytes) AS size, json_agg(DISTINCT jsonb_build_object(
                         'item_id', item_id, 'title', title, 'path', path)) AS places
                FROM loc GROUP BY sha HAVING count(DISTINCT (item_id, path)) > 1
                ORDER BY max(size_bytes) DESC LIMIT 50
                """
            )
        )
        groups_confirmed = [
            {"sha256": r.sha, "size_bytes": int(r.size or 0), "places": r.places, "confirmed": True}
            for r in confirmed
        ]
        shas = {g["sha256"] for g in groups_confirmed}
        candidates = await conn.execute(
            text(
                """
                SELECT lower(v.original_name) AS name, b.size_bytes AS size, count(*) AS n,
                       count(DISTINCT v.blob_sha256) AS distinct_hashes, array_agg(DISTINCT v.blob_sha256) AS shas,
                       json_agg(jsonb_build_object('item_id', i.id, 'title', i.display_title,
                         'path', COALESCE(v.relative_path, v.original_name))) AS places
                FROM items i JOIN item_versions v ON v.id = i.current_version_id
                JOIN blobs b ON b.sha256 = v.blob_sha256
                WHERE i.deleted_at IS NULL AND b.size_bytes > 0
                GROUP BY 1, 2 HAVING count(*) > 1 ORDER BY b.size_bytes DESC LIMIT 50
                """
            )
        )
        # 이름·크기만 같고 해시가 다른(또는 아직 확정되지 않은) 묶음만 후보로 둔다
        groups_candidate = [
            {
                "name": r.name,
                "size_bytes": int(r.size),
                "count": int(r.n),
                "places": r.places,
                "confirmed": False,
            }
            for r in candidates
            if int(r.distinct_hashes) > 1 or not (set(r.shas) & shas)
        ]
    return {
        "confirmed": groups_confirmed,
        "candidates": groups_candidate,
        "note": "확정 중복은 내용 해시(sha256)가 같은 것입니다. 이름·크기가 같아도 해시가 다르면 다른 파일입니다. 삭제 기능은 없습니다.",
    }


class DiagnoseIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_INPUT * 5)


@router.post("/diagnostics/analyze")
async def diagnostics(body: DiagnoseIn) -> dict[str, Any]:
    d = analyze_error(body.text)
    return {
        "matched": d.matched,
        "cause": d.cause,
        "checks": d.checks,
        "fix": d.fix,
        "other_causes": d.other_causes,
        "truncated": d.truncated,
        "stored": False,
    }


async def _probe(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    try:
        r = await client.get(url)
        return ("ok", "") if r.status_code < 500 else ("down", f"HTTP {r.status_code}")
    except httpx.HTTPError as exc:
        return "down", type(exc).__name__


@router.get("/system/status")
async def system_status(request: Request) -> dict[str, Any]:
    ctx = request.app.state.ctx
    services: list[dict[str, Any]] = []
    try:
        async with _engine(request).connect() as conn:
            q = (
                await conn.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE state IN ('queued','running')) AS active, "
                        "count(*) FILTER (WHERE state = 'failed') AS failed FROM jobs"
                    )
                )
            ).one()
            # 단계별 처리 시간(최근 24시간 평균·최대, 처리 완료 단계 기준) — Phase 46 지표
            steps = [
                {
                    "step": r.step,
                    "count": int(r.n),
                    "avg_ms": int(r.avg_ms or 0),
                    "max_ms": int(r.max_ms or 0),
                }
                for r in await conn.execute(
                    text(
                        "SELECT step, count(*) AS n, avg((output_ref->>'duration_ms')::numeric) AS avg_ms, "
                        "max((output_ref->>'duration_ms')::numeric) AS max_ms FROM job_step_outputs "
                        "WHERE created_at >= :since AND output_ref ? 'duration_ms' GROUP BY step ORDER BY step"
                    ),
                    {"since": ctx.clock() - timedelta(hours=24)},
                )
            ]
        services.append({"key": "db", "label": "데이터베이스", "state": "ok", "detail": ""})
        active_jobs: int | None = int(q.active)
        failed_jobs: int | None = int(q.failed)
    except Exception as exc:
        services.append({"key": "db", "label": "데이터베이스", "state": "down", "detail": type(exc).__name__})
        active_jobs = failed_jobs = None
        steps = []
    queue_length: int | None = None
    try:
        import redis.asyncio as aioredis

        r = aioredis.from_url(ctx.service("redis_url"), socket_timeout=1.5)
        await r.ping()
        # 큐 길이: 바로 처리할 메시지 + 미뤄 둔 메시지(재시도 대기)
        queue_length = int(await r.llen("dramatiq:default")) + int(await r.llen("dramatiq:default.DQ"))
        await r.aclose()
        services.append({"key": "queue", "label": "작업 큐", "state": "ok", "detail": ""})
    except Exception as exc:
        services.append({"key": "queue", "label": "작업 큐", "state": "down", "detail": type(exc).__name__})
    probes = [
        ("embedding", "의미 검색 모델", os.environ.get("DMI_EMBED_URL", "http://embedding:8200") + "/health"),
        ("ocr", "이미지 글자 인식", os.environ.get("DMI_OCR_URL", "http://ocr:8100") + "/health"),
        ("tika", "문서 읽기", os.environ.get("DMI_TIKA_URL", "http://tika:9998") + "/version"),
        (
            "bridge",
            "ChatGPT 연결",
            os.environ.get("DMI_BRIDGE_URL", "http://chatgpt-bridge:8300") + "/health",
        ),
    ]
    async with httpx.AsyncClient(timeout=1.5) as client:
        results = await asyncio.gather(*(_probe(client, url) for _, _, url in probes))
    for (key, label, _), (state, detail) in zip(probes, results, strict=True):
        services.append({"key": key, "label": label, "state": state, "detail": detail})
    # PC 실측값은 호스트 에이전트에서 (Phase 41). 없거나 멈추면 null이고 화면은 브라우저 정보만 보인다
    agent_state, live = await ctx.service("host_agent").metrics()
    return {
        "measured_at": ctx.clock().isoformat(),
        "services": services,
        "active_jobs": active_jobs,
        "failed_jobs": failed_jobs,
        "queue_length": queue_length,
        "step_durations": steps,
        "data_root": ctx.gate_snapshot.data_root if ctx.gate_snapshot else None,
        "agent": {"state": agent_state, "measured_at": live.get("measured_at") if live else None},
        "cpu_percent": live.get("cpu_percent") if live else None,
        "memory_percent": live["memory"]["percent"] if live else None,
        "memory": live.get("memory") if live else None,
        "disks": live.get("disks") if live else None,
        "containers": live.get("docker") if live else None,
        "bitlocker": live.get("bitlocker") if live else None,
    }


@router.get("/system/capabilities")
async def capabilities(request: Request) -> dict[str, Any]:
    async with _engine(request).connect() as conn:
        done = (
            await conn.execute(
                text("SELECT count(*) FROM assistant_runs WHERE state IN ('completed','partial')")
            )
        ).scalar()
    agent_state, _live = await request.app.state.ctx.service("host_agent").metrics()
    return {
        "live_metrics": agent_state == "ok",
        "allowed_operations": ALLOWED_OPERATIONS,
        "policies": {
            "shell": "blocked",
            "delete": "disabled",
            "move": "disabled",
            "copy": "confirm",
            "preserve_originals": True,
        },
        "completed_runs": int(done or 0),
    }


# --- 로컬 사용 이벤트 (Phase 46, PRD UI-12): 외부로 보내지 않는다 ---


class UsageIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    props: dict[str, Any] = Field(default_factory=dict)


@router.post("/usage", status_code=204)
async def record_usage(request: Request, body: UsageIn) -> None:
    from dropmyinfo.adapters.inbound.http.errors import ApiError
    from dropmyinfo.adapters.outbound.postgres.usage_store import PgUsageStore
    from dropmyinfo.domain.usage import CLIENT_EVENTS

    if body.name not in CLIENT_EVENTS or len(body.props) > 8:
        raise ApiError(422, "USAGE_EVENT_REJECTED", "알 수 없는 사용 이벤트입니다.")
    await PgUsageStore(_engine(request)).record(body.name, body.props, request.app.state.ctx.clock())


@router.get("/usage/summary")
async def usage_summary(request: Request, days: int = 30) -> dict[str, Any]:
    from dropmyinfo.adapters.outbound.postgres.usage_store import PgUsageStore

    return await PgUsageStore(_engine(request)).summary(request.app.state.ctx.clock(), max(1, min(days, 180)))
