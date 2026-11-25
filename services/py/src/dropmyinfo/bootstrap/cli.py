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
    return 2


if __name__ == "__main__":
    sys.exit(main())
