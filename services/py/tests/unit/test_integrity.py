"""무결성 검사 (Phase 39): 파일 1개 변조·누락·크기 불일치·남는 파일을 보고하고 아무것도 고치지 않는다."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dropmyinfo.adapters.outbound.integrity import check_integrity


def put(root: Path, data: bytes) -> str:
    sha = hashlib.sha256(data).hexdigest()
    f = root / "originals" / sha[:2] / sha[2:4] / sha
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return sha


class Conn:
    def __init__(self, blobs: dict[str, int]) -> None:
        self.blobs = blobs

    def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
        sql = str(stmt)
        if "FROM blobs" in sql:
            return SimpleNamespace(
                all=lambda: [SimpleNamespace(sha256=k, size_bytes=v) for k, v in self.blobs.items()]
            )
        return [
            SimpleNamespace(id="i1", display_title="과제", blob_sha256=s) for s in (params or {}).get("s", [])
        ]


def test_reports_tampered_missing_and_orphan(tmp_path: Path) -> None:
    good = put(tmp_path, b"good")
    tampered = put(tmp_path, b"original")
    (tmp_path / "originals" / tampered[:2] / tampered[2:4] / tampered).write_bytes(
        b"changed!"
    )  # 같은 크기 변조
    missing = hashlib.sha256(b"gone").hexdigest()
    orphan = put(tmp_path, b"not in db")
    blobs = {good: 4, tampered: 8, missing: 4}
    r = check_integrity(Conn(blobs), tmp_path, datetime(2026, 11, 27, tzinfo=UTC))  # type: ignore[arg-type]
    assert not r["ok"]
    assert r["corrupted"] == [tampered] and r["missing"] == [missing] and r["size_mismatch"] == []
    assert r["orphans"] == [f"originals/{orphan[:2]}/{orphan[2:4]}/{orphan}"]
    assert {a["sha256"] for a in r["affected_items"]} == {tampered, missing}
    assert (tmp_path / "originals" / orphan[:2] / orphan[2:4] / orphan).exists()  # 지우지 않는다


def test_clean_store_is_ok(tmp_path: Path) -> None:
    a = put(tmp_path, b"a")
    r = check_integrity(Conn({a: 1}), tmp_path, datetime(2026, 11, 27, tzinfo=UTC))  # type: ignore[arg-type]
    assert r["ok"] and r["counts"] == {"missing": 0, "corrupted": 0, "size_mismatch": 0, "orphans": 0}
