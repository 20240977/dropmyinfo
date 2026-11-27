"""dropmyinfo 명령줄 진입점: serve(api), work(worker), migrate, version."""

from __future__ import annotations

import argparse
import sys

from dropmyinfo import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dropmyinfo")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("version", help="버전 출력")
    sub.add_parser("serve", help="API 서버 실행")
    sub.add_parser("work", help="작업 worker 실행")
    sub.add_parser("migrate", help="DB 마이그레이션 적용")
    rx = sub.add_parser("reindex", help="검색 색인(청크·검색 필드·임베딩)이 빠진 자료를 다시 색인")
    rx.add_argument("--all", action="store_true", help="빠진 것만이 아니라 모든 완료 자료를 다시 색인")
    sub.add_parser("rebuild-relations", help="모든 자료의 주제·개체·비슷한 자료 관계를 다시 만든다")
    rs = sub.add_parser("restore-db", help="빈 DB에 백업을 복원한다(start.ps1 -Restore가 부른다)")
    rs.add_argument("name", help="backups 폴더 안 백업 이름")
    la = sub.add_parser(
        "audit-logs", help="로그에 원문·토큰·인증 URL이 남았는지 검사한다(위반이 있으면 종료 코드 1)"
    )
    la.add_argument("--sentinel", action="append", default=[], help="로그에 나오면 안 되는 시험 문자열")
    la.add_argument("--stdin", action="store_true", help="표준 입력(docker logs 등)도 검사한다")
    args = parser.parse_args(argv)

    if args.command == "version":
        print(__version__)
        return 0
    if args.command == "serve":
        from dropmyinfo.bootstrap.server import run_server

        run_server()
        return 0
    if args.command == "work":
        from dropmyinfo.bootstrap.worker import run_worker

        run_worker()
        return 0
    if args.command == "migrate":
        from dropmyinfo.bootstrap.migrate import run_migrations

        run_migrations()
        return 0
    if args.command == "reindex":
        import asyncio

        from dropmyinfo.adapters.inbound.http.context import utc_now
        from dropmyinfo.adapters.outbound.postgres.db import make_engine
        from dropmyinfo.adapters.outbound.postgres.job_commands import PgJobCommands
        from dropmyinfo.bootstrap.container import make_job_queue
        from dropmyinfo.bootstrap.settings import get_settings

        settings = get_settings()

        async def go() -> dict[str, object]:
            engine = make_engine(settings.sqlalchemy_url())
            try:
                cmds = PgJobCommands(engine, make_job_queue(settings))
                return await cmds.reindex(utc_now(), only_missing=not args.all)
            finally:
                await engine.dispose()

        print(asyncio.run(go()))
        return 0
    if args.command == "restore-db":
        # start.ps1 -Restore가 빈 DB를 띄운 뒤 부른다 (구현설계서 18.2): pg_restore → 빠진 원본을 백업에서 채움
        import shutil
        import subprocess

        from dropmyinfo.adapters.outbound.backup import _pg_env
        from dropmyinfo.bootstrap.settings import get_settings

        settings = get_settings()
        folder = settings.data_dir / "backups" / args.name
        if "/" in args.name or args.name.startswith(".") or not (folder / "db.dump").exists():
            print(f"백업을 찾을 수 없습니다: {args.name}")
            return 1
        env, db = _pg_env(settings.sqlalchemy_url())
        r = subprocess.run(  # noqa: S603 - 고정 인자, 셸 없음
            ["pg_restore", "--no-owner", "--exit-on-error", "-d", db, str(folder / "db.dump")],  # noqa: S607
            env=env,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            print("pg_restore 실패:", r.stderr.strip()[-500:])
            return 1
        # 복원한 DB는 백업한 설치의 ID를 갖고 있다. 의도한 복원이므로 지금 데이터 루트의 설치 ID로 맞춘다
        # (그대로 두면 시작 확인이 '다른 설치의 데이터베이스'로 막는다)
        import json as _json

        from sqlalchemy import create_engine, text

        install = settings.config_dir / "install.json"
        if install.exists():
            new_id = _json.loads(install.read_text(encoding="utf-8")).get("installation_id")
            eng = create_engine(settings.sqlalchemy_url().replace("+asyncpg", "+psycopg"))
            with eng.begin() as conn:
                conn.execute(text("UPDATE installation SET id = :id"), {"id": new_id})
            eng.dispose()
        restored = 0
        for src in (folder / "originals").rglob("*"):
            if src.is_file():
                dst = settings.data_dir / src.relative_to(folder)
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    restored += 1
        print(f"복원 완료: DB와 원본 {restored}개")
        return 0
    if args.command == "rebuild-relations":
        import asyncio

        from sqlalchemy import text

        from dropmyinfo.adapters.inbound.http.context import utc_now
        from dropmyinfo.adapters.outbound.postgres.db import make_engine
        from dropmyinfo.adapters.outbound.postgres.relations_store import rebuild_item_relations
        from dropmyinfo.bootstrap.settings import get_settings

        settings = get_settings()

        async def rebuild_all() -> dict[str, int]:
            engine = make_engine(settings.sqlalchemy_url())
            try:
                async with engine.connect() as conn:
                    ids = [
                        r.id
                        for r in await conn.execute(text("SELECT id FROM items WHERE deleted_at IS NULL"))
                    ]
                total = 0
                for item_id in ids:
                    async with engine.begin() as conn:
                        total += await conn.run_sync(rebuild_item_relations, item_id, utc_now())
                return {"items": len(ids), "relations": total}
            finally:
                await engine.dispose()

        print(asyncio.run(rebuild_all()))
        return 0
    if args.command == "audit-logs":
        return _audit_logs(args.sentinel, args.stdin)
    return 2


def _audit_logs(sentinels: list[str], use_stdin: bool) -> int:
    import json

    from dropmyinfo.bootstrap.settings import get_settings
    from dropmyinfo.domain.log_audit import audit_lines

    settings = get_settings()
    secrets = []
    for name in ("agent-token", "db-password", "app-secret.key"):
        f = settings.data_dir / "config" / name
        if f.is_file():
            secrets.append(f.read_text(encoding="utf-8", errors="replace").strip())
    findings = []
    files = sorted((settings.data_dir / "logs").glob("*.log*"))
    lines = 0
    for f in files:
        with f.open(encoding="utf-8", errors="replace") as fh:
            body = fh.read().splitlines()
        lines += len(body)
        findings += audit_lines(f.name, body, secrets, sentinels)
    if use_stdin:
        body = sys.stdin.read().splitlines()
        lines += len(body)
        findings += audit_lines("stdin", body, secrets, sentinels)
    out = [{"source": x.source, "line": x.line_no, "rule": x.rule} for x in findings]
    print(
        json.dumps(
            {"files": [f.name for f in files], "lines": lines, "findings": out[:200]}, ensure_ascii=False
        )
    )
    return 1 if out else 0


if __name__ == "__main__":
    sys.exit(main())
