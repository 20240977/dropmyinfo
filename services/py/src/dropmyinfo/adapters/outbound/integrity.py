"""무결성 검사 (Phase 39, FR-STO-008, NFR-REL-003).

원본은 내용 주소(originals/aa/bb/<sha256>)로 보관한다. 검사는 읽기만 하고 아무것도 고치거나 지우지 않는다.
- missing: DB(blobs)에 있는데 파일이 없다 → 그 원본을 쓰는 자료 목록과 함께 보고
- corrupted: 파일 내용의 SHA-256이 이름(=DB의 해시)과 다르다(변조·디스크 오류)
- size_mismatch: 크기가 DB 기록과 다르다
- orphans: 파일은 있는데 DB에 없다(지워도 되는지 사용자가 판단, 자동 삭제 안 함)
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

CHUNK = 1024 * 1024
_SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_LISTED = 200


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def check_integrity(
    conn: Connection, data_dir: Path, now: datetime, on_progress: Callable[[int, int], None] | None = None
) -> dict[str, Any]:
    rows = conn.execute(text("SELECT sha256, size_bytes FROM blobs ORDER BY sha256")).all()
    known = {r.sha256: int(r.size_bytes or 0) for r in rows}
    missing: list[str] = []
    corrupted: list[str] = []
    size_mismatch: list[str] = []
    for n, (sha, size) in enumerate(known.items(), 1):
        f = data_dir / "originals" / sha[:2] / sha[2:4] / sha
        if not f.is_file():
            missing.append(sha)
        else:
            if f.stat().st_size != size:
                size_mismatch.append(sha)
            if _sha_file(f) != sha:
                corrupted.append(sha)
        if on_progress and (n % 50 == 0 or n == len(known)):
            on_progress(n, len(known))
    orphans: list[str] = []
    root = data_dir / "originals"
    if root.is_dir():
        for f in root.rglob("*"):
            if f.is_file() and _SHA.match(f.name) and f.name not in known:
                orphans.append(f.relative_to(data_dir).as_posix())
    bad = sorted(set(missing) | set(corrupted) | set(size_mismatch))
    affected: list[dict[str, Any]] = []
    if bad:
        affected = [
            {"item_id": str(r.id), "title": r.display_title, "sha256": r.blob_sha256}
            for r in conn.execute(
                text(
                    "SELECT i.id, i.display_title, v.blob_sha256 FROM items i "
                    "JOIN item_versions v ON v.id = i.current_version_id "
                    "WHERE i.deleted_at IS NULL AND v.blob_sha256 = ANY(:s) ORDER BY i.display_title"
                ),
                {"s": bad[:MAX_LISTED]},
            )
        ]
    return {
        "checked_at": now.isoformat(),
        "ok": not bad,
        "blob_count": len(known),
        "missing": missing[:MAX_LISTED],
        "corrupted": corrupted[:MAX_LISTED],
        "size_mismatch": size_mismatch[:MAX_LISTED],
        "orphans": orphans[:MAX_LISTED],
        "counts": {
            "missing": len(missing),
            "corrupted": len(corrupted),
            "size_mismatch": len(size_mismatch),
            "orphans": len(orphans),
        },
        "affected_items": affected,
    }
