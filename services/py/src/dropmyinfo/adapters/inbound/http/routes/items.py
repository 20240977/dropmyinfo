"""자료 API (구현설계서 15.2). 이후 Phase에서 목록·상세·버전·메모 등을 추가한다."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.adapters.outbound.postgres.job_commands import JobCommandError
from dropmyinfo.application.upload_service import IngestError
from dropmyinfo.domain.viewer import original_delivery

router = APIRouter(prefix="/api/v1")


class PasswordIn(BaseModel):
    password: str = Field(min_length=1, max_length=512)


@router.post("/items/{item_id}/password")
async def submit_password(request: Request, item_id: UUID, body: PasswordIn) -> dict[str, Any]:
    """암호 문서를 다시 처리한다. 비밀번호는 메모리에서 worker에 한 번만 전달되고 저장되지 않는다 (FR-EXT-010)."""
    ctx = request.app.state.ctx
    engine = ctx.service("engine")
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT j.id FROM jobs j JOIN items i ON i.id = j.item_id WHERE j.item_id = :id "
                    "AND i.processing_state = 'NEEDS_PASSWORD' ORDER BY j.created_at DESC LIMIT 1"
                ),
                {"id": item_id},
            )
        ).first()
        if row is None:
            raise ApiError(409, "PASSWORD_NOT_NEEDED", "이 자료는 비밀번호가 필요한 상태가 아닙니다.")
        await conn.execute(
            text(
                "UPDATE jobs SET state = 'queued', current_step = 'extract', finished_at = NULL, "
                "options = jsonb_build_object('needs_secret', true) WHERE id = :j"
            ),
            {"j": row.id},
        )
    ctx.service("job_secrets").put(row.id, body.password)
    ctx.service("job_queue").enqueue(row.id, "extract")
    return {"job_id": str(row.id)}


@router.get("/items")
async def list_items(
    request: Request,
    status: str = "all",
    sort: str = "saved",
    cursor: str | None = None,
    limit: int = 50,
    trashed: bool = False,
) -> dict[str, Any]:
    """trashed=true면 삭제함(앱 기록만 삭제한 자료) 목록."""
    q = request.app.state.ctx.service("item_queries")
    result: dict[str, Any] = await q.list_items(status, sort, cursor, max(1, min(limit, 200)), trashed)
    return result


@router.get("/items/{item_id}")
async def get_item(request: Request, item_id: UUID) -> dict[str, Any]:
    item = await request.app.state.ctx.service("item_queries").get_item(item_id)
    if item is None:
        raise ApiError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.")
    result: dict[str, Any] = item
    return result


@router.get("/items/{item_id}/content")
async def item_content(request: Request, item_id: UUID) -> dict[str, Any]:
    """뷰어용 본문 블록: 블록마다 사용자에게 보이는 위치(PDF 4쪽, Sheet1!B12:D18 등)를 함께 준다."""
    result: dict[str, Any] | None = await request.app.state.ctx.service("item_content").content(item_id)
    if result is None:
        raise ApiError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.")
    return result


@router.get("/items/{item_id}/original")
async def item_original(request: Request, item_id: UUID, download: int = 0) -> FileResponse:
    """보관 원본. PDF·이미지·텍스트만 inline, 나머지는 내려받기로만 준다 (NFR-SEC-008)."""
    ctx = request.app.state.ctx
    ref = await ctx.service("item_content").original_ref(item_id)
    path = ctx.service("blobs").path_of(ref["sha256"]) if ref and ref["sha256"] else None
    if ref is None or path is None or not path.is_file():
        raise ApiError(404, "NOT_FOUND", "원본을 찾을 수 없습니다.")
    ext = "URL" if ref["item_kind"] == "url" else ref["ext"]
    name = ref["original_name"] if ref["item_kind"] != "url" else "url.txt"
    d = original_delivery(ext, name, bool(download))
    return FileResponse(
        path,
        media_type=d.media_type,
        headers={
            "Content-Disposition": d.content_disposition,
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/items/{item_id}/thumbnail")
async def thumbnail(request: Request, item_id: UUID) -> FileResponse:
    ctx = request.app.state.ctx
    item = await ctx.service("item_queries").get_item(item_id)
    sha = None
    if item:
        async with ctx.service("engine").connect() as conn:
            sha = (
                await conn.execute(
                    text(
                        "SELECT v.blob_sha256 FROM items i JOIN item_versions v ON v.id = i.current_version_id "
                        "WHERE i.id = :id"
                    ),
                    {"id": item_id},
                )
            ).scalar()
    path = ctx.service("settings").data_dir / "previews" / str(sha) / "thumb.png" if sha else None
    if path is None or not path.is_file():
        raise ApiError(404, "NOT_FOUND", "미리보기가 없습니다.")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/jobs")
async def list_jobs(request: Request) -> dict[str, Any]:
    ctx = request.app.state.ctx
    result: dict[str, Any] = await ctx.service("item_queries").list_jobs(ctx.clock())
    return result


class RetryIn(BaseModel):
    method: str = "default"


async def _cmd(coro: Any) -> dict[str, Any]:
    try:
        result: dict[str, Any] = await coro
        return result
    except JobCommandError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc


@router.post("/jobs/{job_id}/retry")
async def retry_job(request: Request, job_id: UUID, body: RetryIn | None = None) -> dict[str, Any]:
    ctx = request.app.state.ctx
    return await _cmd(ctx.service("job_commands").retry(job_id, (body or RetryIn()).method, ctx.clock()))


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(request: Request, job_id: UUID) -> dict[str, Any]:
    ctx = request.app.state.ctx
    return await _cmd(ctx.service("job_commands").cancel(job_id, ctx.clock()))


@router.post("/jobs/retry-failed")
async def retry_failed(request: Request) -> dict[str, Any]:
    ctx = request.app.state.ctx
    return await _cmd(ctx.service("job_commands").retry_all_failed(ctx.clock()))


@router.post("/items/{item_id}/reprocess")
async def reprocess_item(request: Request, item_id: UUID) -> dict[str, Any]:
    ctx = request.app.state.ctx
    return await _cmd(ctx.service("job_commands").reprocess(item_id, ctx.clock()))


# --- 편집·메모·이력 (Phase 17, FR-EDT-001~007) ---


async def _edit(coro: Any) -> dict[str, Any]:
    try:
        result: dict[str, Any] = await coro
        return result
    except IngestError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc


class VersionIn(BaseModel):
    base_version_id: UUID
    body: str
    title: str | None = Field(default=None, max_length=500)


@router.post("/items/{item_id}/versions")
async def save_version(request: Request, item_id: UUID, body: VersionIn) -> dict[str, Any]:
    """메모·Markdown 본문 저장 → 새 버전. 편집 시작 후 다른 버전이 저장됐으면 409."""
    svc = request.app.state.ctx.service("edits")
    return await _edit(svc.save_body(item_id, body.base_version_id, body.body, body.title))


class AnnotationIn(BaseModel):
    body: str = Field(max_length=20_000)


@router.get("/items/{item_id}/annotation")
async def get_annotation(request: Request, item_id: UUID) -> dict[str, Any]:
    return await _edit(request.app.state.ctx.service("edits").annotation(item_id))


@router.put("/items/{item_id}/annotation")
async def put_annotation(request: Request, item_id: UUID, body: AnnotationIn) -> dict[str, Any]:
    return await _edit(request.app.state.ctx.service("edits").save_annotation(item_id, body.body))


class ItemPatch(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    tags: list[str] | None = Field(default=None, max_length=50)


@router.patch("/items/{item_id}")
async def patch_item(request: Request, item_id: UUID, body: ItemPatch) -> dict[str, Any]:
    """사용자 제목(빈 값이면 자동 제목으로 되돌림)과 사용자 태그."""
    svc = request.app.state.ctx.service("edits")
    return await _edit(svc.update_meta(item_id, body.title, "title" in body.model_fields_set, body.tags))


OPEN_MESSAGES = {
    "TYPE_NOT_ALLOWED": "이 형식은 안전을 위해 외부 앱으로 열지 않습니다. 원본 내려받기를 쓰세요.",
    "ORIGINAL_MISSING": "보관한 원본을 찾지 못했거나 내용이 바뀌었습니다. 무결성 검사를 확인하세요.",
    "AGENT_UNAVAILABLE": "PC 실측 에이전트가 꺼져 있어 열 수 없습니다. scripts\\start.ps1을 다시 실행하세요.",
}


@router.post("/items/{item_id}/open")
async def open_item(request: Request, item_id: UUID) -> dict[str, Any]:
    """외부 기본 앱으로 원본 열기 (PRD UI-6.3): 에이전트가 읽기 전용 임시 사본을 연다. 내부 원본 경로는 노출하지 않는다."""
    from sqlalchemy import text

    ctx = request.app.state.ctx
    async with ctx.service("engine").connect() as conn:
        r = (
            await conn.execute(
                text(
                    "SELECT i.ext, v.original_name, v.blob_sha256 FROM items i "
                    "JOIN item_versions v ON v.id = i.current_version_id WHERE i.id = :id AND i.deleted_at IS NULL"
                ),
                {"id": item_id},
            )
        ).first()
    if r is None or not r.blob_sha256:
        raise ApiError(404, "NOT_FOUND", "자료를 찾을 수 없습니다.", False)
    ext = r.original_name.rsplit(".", 1)[-1] if "." in r.original_name else r.ext
    status, body = await ctx.service("host_agent").open_original(r.blob_sha256, ext.lower(), r.original_name)
    if status != 200:
        code = str(body.get("code", "AGENT_UNAVAILABLE"))
        raise ApiError(
            status if status in (404, 422, 503) else 502,
            code,
            OPEN_MESSAGES.get(code, "원본을 열지 못했습니다."),
            code == "AGENT_UNAVAILABLE",
        )
    return {"opened": True}


@router.get("/items/{item_id}/versions")
async def item_versions(request: Request, item_id: UUID) -> dict[str, Any]:
    return await _edit(request.app.state.ctx.service("edits").versions(item_id))


@router.post("/items/{item_id}/versions/{version_id}/restore")
async def restore_version(request: Request, item_id: UUID, version_id: UUID) -> dict[str, Any]:
    """이전 버전 복원: 새 버전으로 만들고 다시 처리한다(FR-EDT-004)."""
    return await _edit(request.app.state.ctx.service("edits").restore_version(item_id, version_id))


@router.delete("/items/{item_id}")
async def delete_item(request: Request, item_id: UUID) -> dict[str, Any]:
    """앱 기록만 삭제함으로 옮긴다(FR-STO-007). PC의 원본 파일과 내부 원본은 지우지 않는다."""
    return await _edit(request.app.state.ctx.service("edits").set_deleted(item_id, True))


@router.post("/items/{item_id}/restore")
async def restore_item(request: Request, item_id: UUID) -> dict[str, Any]:
    return await _edit(request.app.state.ctx.service("edits").set_deleted(item_id, False))


@router.get("/items/{item_id}/history")
async def item_history(request: Request, item_id: UUID) -> dict[str, Any]:
    return await _edit(request.app.state.ctx.service("edits").history(item_id))
