"""격리 실행 시험용 처리기 (자식 프로세스에서 모듈 경로로 불러온다)."""

from __future__ import annotations

import os
import time

from dropmyinfo.adapters.outbound.extractors.base import Source
from dropmyinfo.domain.document import Block, NormalizedDocument


class Slow:
    name = "slow"
    version = "0"
    factory_path = "tests.unit.slow_extractor:Slow"

    def can_handle(self, mime: str, ext: str) -> bool:
        return True

    def extract(self, src: Source) -> NormalizedDocument:
        time.sleep(30)
        return NormalizedDocument(blocks=())


class Crash:
    name = "crash"
    version = "0"
    factory_path = "tests.unit.slow_extractor:Crash"

    def can_handle(self, mime: str, ext: str) -> bool:
        return True

    def extract(self, src: Source) -> NormalizedDocument:
        os._exit(13)  # 파서 비정상 종료 흉내


class Echo:
    name = "echo"
    version = "0"
    factory_path = "tests.unit.slow_extractor:Echo"

    def can_handle(self, mime: str, ext: str) -> bool:
        return True

    def extract(self, src: Source) -> NormalizedDocument:
        return NormalizedDocument(
            blocks=(Block("paragraph", src.path.read_text("utf-8"), {"type": "text_lines"}),)
        )
