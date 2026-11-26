"""내부 백업·복원 검증 API (Phase 38, 구현설계서 18.2, FR-EXP-005·006).

- POST /backups: 백업 작업(202). worker가 쓰기를 멈추고 pg_dump·원본 증분·매니페스트를 만든다.
- GET /backups: 백업 목록(만든 시각·크기·자료 수·복원 검증 결과)
- POST /backups/{name}/validate: 임시 DB에 복원해 비교하는 검증 작업(202)
- GET /backups/jobs/{job_id}: 백업·검증 작업 상태
실제 전환(복원)은 서비스를 멈춰야 하므로 화면에서 하지 않고 `scripts\\start.ps1 -Restore <이름>`으로 한다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from sqlalchemy import text

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.adapters.outbound.backup import list_backups

router = APIRouter(prefix="/api/v1")
NAME = re.compile(r"^\d{8}-\d{6}(-[a-z0-9-]{1,30})?$")


async def _enqueue(request: Request, kind: str, step: str, options: dict[str, Any]) -> dict[str, Any]:
    ctx = request.app.state.ctx
    job_id = uuid4()
    async with ctx.service("engine").begin() as conn:
        # 백업과 복원 검증은 서로 겹치지 않게, 다른 작업은 같은 종류끼리만 막는다
        kinds = ["backup", "restore_validate"] if kind in ("backup", "restore_validate") else [kind]
        busy = (
            await conn.execute(
                text("SELECT count(*) FROM jobs WHERE kind = ANY(:k) AND state IN ('queued','running')"),
                {"k": kinds},
            )
        ).scalar()
        if busy:
            raise ApiError(409, "JOB_BUSY", "같은 작업이 이미 진행 중입니다.", True)
        await conn.execute(
            text(
                "INSERT INTO jobs (id, kind, state, current_step, options, created_at) "
                "VALUES (:id, :k, 'queued', :s, CAST(:o AS jsonb), :now)"
            ),
            {"id": job_id, "k": kind, "s": step, "o": json.dumps(options), "now": ctx.clock()},
        )
    ctx.service("job_queue").enqueue(job_id, step)
    return {"job_id": str(job_id), "state": "queued"}


@router.post("/backups", status_code=202)
async def start_backup(request: Request) -> dict[str, Any]:
    return await _enqueue(request, "backup", "backup", {"tag": ""})


@router.get("/backups")
async def backups(request: Request) -> dict[str, Any]:
    data_dir = Path(request.app.state.ctx.service("settings").data_dir)
    root = request.app.state.ctx.service("settings").data_root_display or None
    return {"location": f"{root}\\backups" if root else None, "backups": list_backups(data_dir)}


@router.post("/backups/{name}/validate", status_code=202)
async def validate(request: Request, name: str) -> dict[str, Any]:
    data_dir = Path(request.app.state.ctx.service("settings").data_dir)
    if not NAME.match(name) or not (data_dir / "backups" / name / "backup.json").exists():
        raise ApiError(404, "NOT_FOUND", "백업을 찾을 수 없습니다.", False)
    return await _enqueue(request, "restore_validate", "restore_validate", {"name": name})


@router.get("/backups/jobs/{job_id}")
async def job(request: Request, job_id: UUID) -> dict[str, Any]:
    async with request.app.state.ctx.service("engine").connect() as conn:
        r = (
            await conn.execute(
                text(
                    "SELECT id, kind, state, result, user_error_message, progress_current, progress_total FROM jobs "
                    "WHERE id = :id AND kind IN ('backup','restore_validate','integrity_check','reindex_all')"
                ),
                {"id": job_id},
            )
        ).first()
    if r is None:
        raise ApiError(404, "NOT_FOUND", "작업을 찾을 수 없습니다.", False)
    return {
        "job_id": str(r.id),
        "kind": r.kind,
        "state": r.state,
        "result": r.result,
        "error": r.user_error_message,
        "progress": {"current": r.progress_current, "total": r.progress_total},
    }


# --- 무결성 검사 (Phase 39, FR-STO-008) ---


@router.post("/storage/integrity-checks", status_code=202)
async def start_integrity(request: Request) -> dict[str, Any]:
    """원본 누락·변조·DB–파일 불일치를 검사한다(읽기만 함). 주간 자동 실행과 같은 작업이다."""
    return await _enqueue(request, "integrity_check", "integrity_check", {"trigger": "user"})


@router.get("/storage/integrity-checks/latest")
async def latest_integrity(request: Request) -> dict[str, Any]:
    async with request.app.state.ctx.service("engine").connect() as conn:
        r = (
            await conn.execute(
                text(
                    "SELECT id, state, result, created_at, finished_at FROM jobs WHERE kind = 'integrity_check' "
                    "ORDER BY created_at DESC LIMIT 1"
                )
            )
        ).first()
    if r is None:
        return {"job_id": None, "state": None, "result": None}
    return {
        "job_id": str(r.id),
        "state": r.state,
        "result": r.result,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }
