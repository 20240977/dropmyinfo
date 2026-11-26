"""내보내기 ZIP 만들기 (Phase 37, 구현설계서 7.6).

동기 함수다. 단일 자료는 api가 스레드에서, 전체는 worker가 작업으로 부른다. 원본은 조각 단위로 읽어 ZIP에 흘려 쓰므로
큰 파일도 메모리에 한꺼번에 올리지 않는다. 쓰는 동안 각 항목의 SHA-256을 계산해 manifest.sha256에 남긴다.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from dropmyinfo import __version__
from dropmyinfo.domain.export import (
    MANIFEST,
    README,
    blocks_to_markdown,
    manifest_text,
    original_name,
    safe_base,
)

CHUNK = 1024 * 1024


def _write(zf: zipfile.ZipFile, name: str, data: bytes, hashes: dict[str, str]) -> None:
    zf.writestr(name, data)
    hashes[name] = hashlib.sha256(data).hexdigest()


def build_export(
    conn: Connection,
    blob_path: Callable[[str], Path],
    dest: Path,
    now: datetime,
    item_ids: list[UUID] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    rows = conn.execute(
        text(
            "SELECT i.id, i.display_title, i.item_kind, i.ext, i.format_cluster, i.saved_at, i.updated_at, "
            "i.current_version_id, v.original_name, v.relative_path, v.source_modified_at, v.blob_sha256, "
            "b.size_bytes, b.mime, a.body AS note, "
            "COALESCE((SELECT json_agg(json_build_object('name', t.name, 'origin', it.origin)) FROM item_tags it "
            "  JOIN tags t ON t.id = it.tag_id WHERE it.item_id = i.id), '[]') AS tags "
            "FROM items i JOIN item_versions v ON v.id = i.current_version_id "
            "LEFT JOIN blobs b ON b.sha256 = v.blob_sha256 "
            "LEFT JOIN user_annotations a ON a.item_id = i.id WHERE i.deleted_at IS NULL "
            "AND (CAST(:all AS boolean) OR i.id = ANY(CAST(:ids AS uuid[]))) ORDER BY i.saved_at, i.id"
        ),
        {"ids": item_ids or [], "all": item_ids is None},
    ).all()
    dest.parent.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    meta_items: list[dict[str, Any]] = []
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        _write(zf, "README.txt", README.encode("utf-8"), hashes)
        for n, r in enumerate(rows, 1):
            iid = str(r.id)
            base = safe_base(r.display_title, iid)
            files: dict[str, str | None] = {
                "original": None,
                "normalized_md": None,
                "normalized_json": None,
                "note": None,
            }
            if r.blob_sha256:
                src = blob_path(r.blob_sha256)
                name = f"originals/{original_name(r.display_title, iid, r.original_name, r.ext)}"
                h = hashlib.sha256()
                # 원본은 이미 압축된 형식이 많아 그대로 담는다(빠르고 표준)
                with (
                    src.open("rb") as fin,
                    zf.open(zipfile.ZipInfo(name, date_time=now.timetuple()[:6]), "w") as fout,
                ):
                    while chunk := fin.read(CHUNK):
                        h.update(chunk)
                        fout.write(chunk)
                hashes[name] = h.hexdigest()
                files["original"] = name
            blocks = [
                {"type": b.block_type, "location": b.location, "text": b.text}
                for b in conn.execute(
                    text(
                        "SELECT block_type, location, text FROM content_blocks WHERE version_id = :v ORDER BY ordinal"
                    ),
                    {"v": r.current_version_id},
                )
            ]
            if blocks:
                md = f"normalized/{base}.md"
                _write(zf, md, blocks_to_markdown(r.display_title, blocks).encode("utf-8"), hashes)
                js = f"normalized/{base}.json"
                body = {"item_id": iid, "version_id": str(r.current_version_id), "blocks": blocks}
                _write(zf, js, json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8"), hashes)
                files["normalized_md"], files["normalized_json"] = md, js
            if r.note and r.note.strip():
                nm = f"notes/{base}.md"
                _write(zf, nm, f"# {r.display_title} — 내 메모\n\n{r.note.strip()}\n".encode(), hashes)
                files["note"] = nm
            tags = r.tags or []
            meta_items.append(
                {
                    "id": iid,
                    "title": r.display_title,
                    "kind": r.item_kind,
                    "ext": r.ext,
                    "format_cluster": r.format_cluster,
                    "original_name": r.original_name,
                    "relative_path": r.relative_path,
                    "size_bytes": int(r.size_bytes or 0),
                    "mime": r.mime,
                    "sha256": r.blob_sha256,
                    "saved_at": r.saved_at.isoformat(),
                    "updated_at": r.updated_at.isoformat(),
                    "source_modified_at": r.source_modified_at.isoformat() if r.source_modified_at else None,
                    "tags": {
                        "user": sorted(t["name"] for t in tags if t["origin"] == "user"),
                        "ai": sorted(t["name"] for t in tags if t["origin"] == "ai"),
                    },
                    "files": files,
                }
            )
            if on_progress:
                on_progress(n, len(rows))
        meta = {
            "format": "dropmyinfo-export/1",
            "app_version": __version__,
            "exported_at": now.isoformat(),
            "item_count": len(meta_items),
            "items": meta_items,
        }
        _write(zf, "metadata.json", json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"), hashes)
        zf.writestr(MANIFEST, manifest_text(hashes).encode("utf-8"))
    return {"item_count": len(meta_items), "file_count": len(hashes) + 1, "bytes": dest.stat().st_size}
