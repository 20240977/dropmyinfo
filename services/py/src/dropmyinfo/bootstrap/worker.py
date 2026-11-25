"""worker 진입점 (`dropmyinfo work`): Dramatiq 프로세스를 실행한다."""

from __future__ import annotations

import os
import sys

from dramatiq.cli import main as dramatiq_main


def run_worker() -> None:
    concurrency = os.environ.get("DMI_WORKER_CONCURRENCY", "2")
    sys.argv = [
        "dramatiq",
        "dropmyinfo.adapters.inbound.worker.actors",
        "--processes",
        "1",
        "--threads",
        concurrency,
    ]
    raise SystemExit(dramatiq_main())
