"""내부 백업과 복원 검증 (Phase 38, 구현설계서 18.2, FR-EXP-004~006, LOC-008, NFR-REL-005).

백업 폴더: <데이터 루트>/backups/<YYYYMMDD-HHMMSS>[-태그]/
    db.dump            pg_dump -Fc (사용자 자료·관계·설정. ChatGPT 토큰은 DB에 없고 auth/는 백업하지 않는다)
    originals/aa/bb/<sha256>   원본(내용 주소). 이전 백업에 같은 해시가 있으면 하드 링크, 아니면 복사
    manifest.sha256    db.dump와 모든 원본의 SHA-256 (sha256sum -c 형식)
    backup.json        만든 시각·앱 버전·스키마 판·자료 수·원본 수·크기
    restore_check.json 복원 검증 결과(검증을 돌린 뒤)

백업하는 동안 쓰기를 멈춘다: Redis 키 dmi:maintenance가 있으면 api는 쓰기 요청을 503(재시도 가능)으로 돌려보내고,
worker는 처리 작업을 잠시 뒤로 미룬다. 키에는 TTL을 걸어 백업이 비정상 종료해도 쓰기가 영원히 막히지 않게 한다.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.engine import make_url

from dropmyinfo import __version__

MAINTENANCE_KEY = "dmi:maintenance"
MAINTENANCE_TTL_S = 30 * 60
CHECK_DB = "dropmyinfo_restore_check"
CHUNK = 1024 * 1024


def _pg_env(url: str) -> tuple[dict[str, str], str]:
    u = make_url(url)
    env = {
        **os.environ,
        "PGHOST": u.host or "postgres",
        "PGPORT": str(u.port or 5432),
        "PGUSER": u.username or "",
        "PGPASSWORD": u.password or "",  # 명령줄에 비밀번호를 두지 않는다
    }
    return env, u.database or "dropmyinfo"


@contextmanager
def writes_paused(redis_url: str, reason: str) -> Iterator[None]:
    import redis

    r = redis.Redis.from_url(redis_url)
    r.set(MAINTENANCE_KEY, json.dumps({"reason": reason}), ex=MAINTENANCE_TTL_S)
    try:
        yield
    finally:
        r.delete(MAINTENANCE_KEY)
        r.close()


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def list_backups(data_dir: Path) -> list[dict[str, Any]]:
    root = data_dir / "backups"
    out = []
    if root.is_dir():
        for d in sorted(root.iterdir(), reverse=True):
            meta = d / "backup.json"
            if d.is_dir() and meta.exists():
                info = json.loads(meta.read_text(encoding="utf-8"))
                check = d / "restore_check.json"
                info["name"] = d.name
                info["restore_check"] = (
                    json.loads(check.read_text(encoding="utf-8")) if check.exists() else None
                )
                out.append(info)
    return out


def _previous(root: Path, current: str) -> Path | None:
    prev = [
        d for d in sorted(root.iterdir()) if d.is_dir() and d.name < current and (d / "backup.json").exists()
    ]
    return prev[-1] if prev else None


def create_backup(
    url: str,
    data_dir: Path,
    now: datetime,
    tag: str = "",
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """쓰기를 멈춘 상태에서 부른다(writes_paused). 백업 폴더 이름과 요약을 돌려준다."""
    root = data_dir / "backups"
    root.mkdir(parents=True, exist_ok=True)
    name = now.strftime("%Y%m%d-%H%M%S") + (f"-{tag}" if tag else "")
    work = root / f".{name}.partial"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    env, db = _pg_env(url)
    subprocess.run(  # noqa: S603 - 고정 인자, 셸 없음
        ["pg_dump", "-Fc", "--no-owner", "-f", str(work / "db.dump"), db],  # noqa: S607
        env=env,
        check=True,
        capture_output=True,
        timeout=60 * 60,
    )
    sync_url = url.replace("+asyncpg", "+psycopg")
    engine = create_engine(sync_url)
    try:
        with engine.connect() as conn:
            shas = [r[0] for r in conn.execute(text("SELECT sha256 FROM blobs ORDER BY sha256"))]
            items = conn.execute(text("SELECT count(*) FROM items WHERE deleted_at IS NULL")).scalar() or 0
            schema = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    finally:
        engine.dispose()
    prev = _previous(root, name)
    manifest: dict[str, str] = {"db.dump": _sha_file(work / "db.dump")}
    linked = copied = missing = 0
    total_bytes = 0
    for n, sha in enumerate(shas, 1):
        rel = f"originals/{sha[:2]}/{sha[2:4]}/{sha}"
        src = data_dir / rel
        dst = work / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        old = prev / rel if prev else None
        if old is not None and old.exists():
            try:
                os.link(old, dst)  # 같은 해시는 이전 백업과 공유(증분)
                linked += 1
            except OSError:
                shutil.copy2(old, dst)
                copied += 1
        elif src.exists():
            shutil.copy2(src, dst)
            copied += 1
        else:
            missing += 1  # 원본 누락은 무결성 검사(Phase 39)가 따로 보고한다
            continue
        manifest[rel] = sha  # 내용 주소라 파일 이름이 곧 해시다(검증 때 다시 계산한다)
        total_bytes += dst.stat().st_size
        if on_progress:
            on_progress(n, len(shas))
    (work / "manifest.sha256").write_text(
        "".join(f"{h}  {p}\n" for p, h in sorted(manifest.items())), encoding="utf-8"
    )
    info = {
        "created_at": now.isoformat(),
        "app_version": __version__,
        "schema_version": schema,
        "tag": tag,
        "item_count": int(items),
        "blob_count": len(shas) - missing,
        "missing_blobs": missing,
        "linked": linked,
        "copied": copied,
        "bytes": total_bytes + (work / "db.dump").stat().st_size,
        "excluded": ["auth/", "config/", "logs/", "uploads/"],
    }
    (work / "backup.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    work.rename(root / name)  # 끝까지 만든 백업만 보이게 한다
    return {"name": name, **info}


def _counts(conn: Connection) -> dict[str, Any]:
    return {
        "items": conn.execute(text("SELECT count(*) FROM items WHERE deleted_at IS NULL")).scalar(),
        "blobs": conn.execute(text("SELECT count(*) FROM blobs")).scalar(),
        "relations": conn.execute(text("SELECT count(*) FROM relations")).scalar(),
        "chunks": conn.execute(text("SELECT count(*) FROM chunks WHERE is_current")).scalar(),
        "blob_hash": conn.execute(
            text("SELECT md5(string_agg(sha256, ',' ORDER BY sha256)) FROM blobs")
        ).scalar(),
    }


def _keyword_top(conn: Connection, q: str) -> list[str]:
    rows = conn.execute(
        text(
            "SELECT i.id FROM items i JOIN item_search_fields f ON f.item_id = i.id "
            "WHERE i.deleted_at IS NULL AND (f.title_norm ILIKE :p OR i.display_title ILIKE :p) "
            "ORDER BY i.saved_at DESC, i.id LIMIT 5"
        ),
        {"p": f"%{q}%"},
    )
    return [str(r[0]) for r in rows]


def validate_backup(url: str, data_dir: Path, name: str, now: datetime) -> dict[str, Any]:
    """임시 DB에 복원해 지금 DB와 비교한다: 자료 수·원본 해시·관계 수·대표 검색 5개, 백업 파일 해시."""
    folder = data_dir / "backups" / name
    if not (folder / "backup.json").exists() or "/" in name or name.startswith("."):
        raise FileNotFoundError(name)
    env, _db = _pg_env(url)
    sync_url = url.replace("+asyncpg", "+psycopg")
    admin = create_engine(make_url(sync_url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    checks: list[dict[str, Any]] = []
    conflicts: list[str] = []
    try:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{CHECK_DB}" WITH (FORCE)'))
            c.execute(text(f'CREATE DATABASE "{CHECK_DB}"'))
        with create_engine(make_url(sync_url).set(database=CHECK_DB)).connect() as c:
            c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            c.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            c.commit()
        r = subprocess.run(  # noqa: S603
            ["pg_restore", "--no-owner", "--exit-on-error", "-d", CHECK_DB, str(folder / "db.dump")],  # noqa: S607
            env=env,
            capture_output=True,
            timeout=60 * 60,
        )
        if r.returncode != 0:
            err = r.stderr.decode("utf-8", "replace")
            if "already exists" not in err:
                conflicts.append("pg_restore 실패: " + err.strip().splitlines()[-1][:200])
        live_engine = create_engine(sync_url)
        check_engine = create_engine(make_url(sync_url).set(database=CHECK_DB))
        with live_engine.connect() as live, check_engine.connect() as chk:
            a, b = _counts(live), _counts(chk)
            info = json.loads((folder / "backup.json").read_text(encoding="utf-8"))
            for k in ("items", "blobs", "relations", "chunks", "blob_hash"):
                checks.append({"name": k, "live": a[k], "restored": b[k], "ok": a[k] == b[k]})
            checks.append(
                {
                    "name": "items_at_backup",
                    "live": info["item_count"],
                    "restored": b["items"],
                    "ok": info["item_count"] == b["items"],
                }
            )
            titles = [
                r[0].split()[0]
                for r in live.execute(
                    text(
                        "SELECT display_title FROM items WHERE deleted_at IS NULL AND length(display_title) > 1 "
                        "ORDER BY saved_at DESC LIMIT 5"
                    )
                )
                if r[0] and r[0].split()
            ]
            for q in titles:
                la, lb = _keyword_top(live, q), _keyword_top(chk, q)
                checks.append({"name": f"search:{q}", "live": la, "restored": lb, "ok": la == lb})
        live_engine.dispose()
        check_engine.dispose()
        # 백업 파일 자체: 매니페스트대로인지(원본은 내용을 다시 해시해 본다)
        bad = []
        for line in (folder / "manifest.sha256").read_text(encoding="utf-8").splitlines():
            h, p = line.split("  ", 1)
            f = folder / p
            if not f.exists() or _sha_file(f) != h:
                bad.append(p)
        checks.append({"name": "manifest", "live": "", "restored": f"{len(bad)}개 불일치", "ok": not bad})
        conflicts += [f"파일 불일치: {p}" for p in bad[:20]]
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{CHECK_DB}" WITH (FORCE)'))
        admin.dispose()
    # 지금 DB가 백업 뒤에 바뀌었으면 수가 다를 수 있다: 그건 충돌이 아니라 '백업 이후 변경'으로 따로 보인다
    report = {
        "checked_at": now.isoformat(),
        "ok": all(c["ok"] for c in checks if c["name"] in ("manifest", "items_at_backup")) and not conflicts,
        "same_as_live": all(c["ok"] for c in checks),
        "checks": checks,
        "conflicts": conflicts,
    }
    (folder / "restore_check.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
