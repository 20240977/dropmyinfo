"""내보내기 API (Phase 37, 구현설계서 7.6, FR-EXP-001~004, AC-11).

- GET /items/{id}/export: 단일 자료 ZIP을 바로 내려준다(임시 파일은 보낸 뒤 지운다).
- POST /exports: 전체 내보내기 작업(202 + job_id). worker가 backups/tmp에 ZIP을 만들고 export.ready 이벤트를 남긴다.
- GET /exports/{job_id}: 상태. GET /exports/{job_id}/download: 내려받기(보낸 뒤 임시 파일 삭제, 다시 받으면 410).
저장 위치는 브라우저가 사용자에게 고르게 한다(showSaveFilePicker, OneDrive 허용). 서버는 사용자 위치에 쓰지 않는다.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from sqlalchemy import text
from starlette.background import BackgroundTask

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.adapters.outbound.export_zip import build_export
from dropmyinfo.domain.filenames import strip_invisible_name

router = APIRouter(prefix="/api/v1")


def tmp_dir(request: Request) -> Path:
    return Path(request.app.state.ctx.service("settings").data_dir) / "backups" / "tmp"


def export_path(data_dir: Path, job_id: UUID) -> Path:
    return Path(data_dir) / "backups" / "tmp" / f"export_{job_id}.zip"


def _download_name(label: str, now_s: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*]', "_", strip_invisible_name(label)).strip(" .")[:60] or "자료"
    return f"DropMyInfo_{safe}_{now_s}.zip"


def _zip_response(path: Path, filename: str) -> FileResponse:
    return FileResponse(
        path,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"export.zip\"; filename*=UTF-8''{quote(filename)}",
            "Cache-Control": "no-store",
        },
        background=BackgroundTask(lambda: path.unlink(missing_ok=True)),
    )


@router.get("/items/{item_id}/export")
async def export_item(request: Request, item_id: UUID) -> FileResponse:
    ctx = request.app.state.ctx
    async with ctx.service("engine").connect() as conn:
        title = (
            await conn.execute(
                text("SELECT display_title FROM items WHERE id = :id AND deleted_at IS NULL"), {"id": item_id}
            )
        ).scalar()
    if title is None:
        raise ApiError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.", False)
    now = ctx.clock()
    dest = tmp_dir(request) / f"item_{uuid4()}.zip"
    blobs = ctx.service("blobs")
    engine = ctx.service("sync_engine")

    def run() -> None:
        with engine.connect() as c:
            build_export(c, blobs.path_of, dest, now, [item_id])

    await asyncio.to_thread(run)
    return _zip_response(dest, _download_name(title, now.strftime("%Y%m%d")))


@router.post("/exports", status_code=202)
async def start_export(request: Request) -> dict[str, Any]:
    ctx = request.app.state.ctx
    job_id = uuid4()
    async with ctx.service("engine").begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO jobs (id, kind, state, current_step, options, created_at) "
                "VALUES (:id, 'export', 'queued', 'export', CAST(:o AS jsonb), :now)"
            ),
            {"id": job_id, "o": json.dumps({"scope": "all"}), "now": ctx.clock()},
        )
    ctx.service("job_queue").enqueue(job_id, "export")
    return {"job_id": str(job_id), "state": "queued"}


async def _job(request: Request, job_id: UUID) -> Any:
    async with request.app.state.ctx.service("engine").connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT id, state, result, error_code, user_error_message, progress_current, progress_total, "
                    "created_at, finished_at FROM jobs WHERE id = :id AND kind = 'export'"
                ),
                {"id": job_id},
            )
        ).first()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "내보내기 작업을 찾을 수 없습니다.", False)
    return row


@router.get("/exports/{job_id}")
async def export_status(request: Request, job_id: UUID) -> dict[str, Any]:
    row = await _job(request, job_id)
    ready = row.state == "succeeded" and export_path(tmp_dir(request).parent.parent, job_id).exists()
    return {
        "job_id": str(row.id),
        "state": row.state,
        "ready": ready,
        "result": row.result,
        "progress": {"current": row.progress_current, "total": row.progress_total},
        "error": row.user_error_message,
    }


@router.get("/exports/{job_id}/download")
async def export_download(request: Request, job_id: UUID) -> FileResponse:
    row = await _job(request, job_id)
    path = export_path(tmp_dir(request).parent.parent, job_id)
    if row.state != "succeeded":
        raise ApiError(409, "EXPORT_NOT_READY", "내보내기를 아직 만드는 중입니다.", True)
    if not path.exists():
        raise ApiError(
            410, "EXPORT_GONE", "이미 내려받았거나 시간이 지나 지운 파일입니다. 다시 내보내세요.", False
        )
    stamp = row.finished_at.strftime("%Y%m%d") if row.finished_at else "export"
    return _zip_response(path, _download_name("전체", stamp))
