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
    return 2


if __name__ == "__main__":
    sys.exit(main())
