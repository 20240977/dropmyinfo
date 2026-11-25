"""수집 API: 연결 폴더(소스), 매니페스트, 재개 가능한 업로드 (구현설계서 15.2)."""

from __future__ import annotations

from collections.abc import Awaitable
from datetime import datetime
from typing import Any, Literal, TypeVar
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from dropmyinfo.adapters.inbound.http.errors import ApiError
from dropmyinfo.application.upload_service import IngestError, ManifestEntry, UploadService

router = APIRouter(prefix="/api/v1")
T = TypeVar("T")
SHA = r"^[0-9a-fA-F]{64}$"


def _svc(request: Request) -> UploadService:
    svc: UploadService = request.app.state.ctx.service("uploads")
    return svc


async def _guard[T](coro: Awaitable[T]) -> T:
    try:
        return await coro
    except IngestError as exc:
        raise ApiError(exc.status, exc.code, exc.message, exc.retryable) from exc


class SourceIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=255)
    kind: Literal["directory", "files"] = "directory"


class SourcePatch(BaseModel):
    file_count: int = Field(ge=0)


@router.post("/sources", status_code=201)
async def create_source(request: Request, body: SourceIn) -> dict[str, Any]:
    ctx = request.app.state.ctx
    sid = uuid4()
    await ctx.service("ingest_repo").create_source(sid, body.kind, body.display_name.strip(), ctx.clock())
    return {"id": str(sid), "display_name": body.display_name.strip(), "kind": body.kind}


@router.get("/sources")
async def list_sources(request: Request) -> dict[str, Any]:
    rows = await request.app.state.ctx.service("ingest_repo").list_sources()
    return {"sources": rows}


@router.patch("/sources/{source_id}")
async def touch_source(request: Request, source_id: UUID, body: SourcePatch) -> dict[str, bool]:
    ctx = request.app.state.ctx
    await ctx.service("ingest_repo").touch_source(source_id, body.file_count, ctx.clock())
    return {"ok": True}


class ManifestFile(BaseModel):
    relative_path: str = Field(max_length=1024)
    filename: str = Field(max_length=255)
    size: int = Field(ge=0)
    sha256: str = Field(pattern=SHA)
    last_modified: datetime | None = None


class ManifestIn(BaseModel):
    source_id: UUID | None = None
    files: list[ManifestFile] = Field(max_length=500)


@router.post("/ingest/manifests")
async def manifests(request: Request, body: ManifestIn) -> dict[str, Any]:
    entries = [
        ManifestEntry(f.relative_path, f.filename, f.size, f.sha256, f.last_modified) for f in body.files
    ]
    results = await _svc(request).check_manifest(body.source_id, entries)
    return {"results": results}


class UploadIn(BaseModel):
    sha256: str = Field(pattern=SHA)
    size: int = Field(ge=0)
    filename: str = Field(min_length=1, max_length=255)
    relative_path: str | None = Field(default=None, max_length=1024)
    source_id: UUID | None = None
    last_modified: datetime | None = None
    part_size: int = 8 * 1024 * 1024
    duplicate_policy: Literal["add_source", "new_item"] = "add_source"


def _upload_json(rec: Any) -> dict[str, Any]:
    return {
        "upload_id": str(rec.id),
        "part_size": rec.part_size,
        "total_parts": rec.total_parts,
        "received_parts": list(rec.received_parts),
        "state": rec.state,
        "result": rec.result,
    }


@router.post("/uploads", status_code=201)
async def create_upload(request: Request, body: UploadIn) -> dict[str, Any]:
    rec = await _guard(
        _svc(request).create(
            sha256=body.sha256,
            size=body.size,
            filename=body.filename,
            relative_path=body.relative_path,
            source_id=body.source_id,
            source_modified_at=body.last_modified,
            part_size=body.part_size,
            duplicate_policy=body.duplicate_policy,
        )
    )
    return _upload_json(rec)


@router.get("/uploads/{upload_id}")
async def upload_status(request: Request, upload_id: UUID) -> dict[str, Any]:
    return _upload_json(await _guard(_svc(request).status(upload_id)))


@router.put("/uploads/{upload_id}/parts/{part}")
async def upload_part(request: Request, upload_id: UUID, part: int) -> dict[str, Any]:
    data = await request.body()
    return _upload_json(await _guard(_svc(request).put_part(upload_id, part, data)))


@router.post("/uploads/{upload_id}/complete")
async def complete_upload(request: Request, upload_id: UUID) -> dict[str, Any]:
    return await _guard(_svc(request).complete(upload_id))


class LinkFile(BaseModel):
    relative_path: str = Field(max_length=1024)
    sha256: str = Field(pattern=SHA)


class LinksIn(BaseModel):
    source_id: UUID
    files: list[LinkFile] = Field(max_length=500)


@router.post("/ingest/links")
async def link_existing(request: Request, body: LinksIn) -> dict[str, int]:
    linked = await _svc(request).link_existing(
        body.source_id, [(f.relative_path, f.sha256) for f in body.files]
    )
    return {"linked": linked}


class SeenIn(BaseModel):
    relative_paths: list[str] = Field(max_length=10000)


@router.post("/sources/{source_id}/seen")
async def source_seen(request: Request, source_id: UUID, body: SeenIn) -> dict[str, int]:
    ctx = request.app.state.ctx
    missing = await ctx.service("ingest_repo").mark_seen(source_id, body.relative_paths, ctx.clock())
    return {"missing": missing}


class NoteIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str = Field(max_length=1_000_000)
    tags: list[str] = Field(default_factory=list, max_length=50)


class UrlIn(BaseModel):
    url: str = Field(min_length=1, max_length=4096)


@router.post("/ingest/text", status_code=201)
async def ingest_text(request: Request, body: NoteIn) -> dict[str, Any]:
    svc = request.app.state.ctx.service("capture")
    return await _guard(svc.create_note(body.title, body.body, body.tags))


@router.post("/ingest/url", status_code=201)
async def ingest_url(request: Request, body: UrlIn) -> dict[str, Any]:
    svc = request.app.state.ctx.service("capture")
    return await _guard(svc.create_url(body.url))
