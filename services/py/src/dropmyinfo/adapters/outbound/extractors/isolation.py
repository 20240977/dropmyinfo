"""처리기 격리 실행: 별도 프로세스 + 시간 제한 (구현설계서 10.3, SRS 21.2 '파서 크래시는 격리').

파서가 멈추거나 비정상 종료해도 worker 프로세스는 살아남는다.
"""

from __future__ import annotations

import concurrent.futures as cf
import multiprocessing
import threading
from collections.abc import Callable

from dropmyinfo.adapters.outbound.extractors.base import ExtractionError, Extractor, Source
from dropmyinfo.domain.document import NormalizedDocument

# 자식 프로세스에서 처리기를 이름으로 다시 만든다 (처리기 객체를 직렬화하지 않음)
_FACTORIES: dict[str, Callable[[], Extractor]] = {}


def register_factory(name: str, factory: Callable[[], Extractor]) -> None:
    _FACTORIES[name] = factory


def _run_in_child(name: str, src: Source) -> str:
    if ":" in name:  # "패키지.모듈:팩토리" 형식 (테스트·확장 처리기)
        import importlib

        module, attr = name.split(":", 1)
        return str(getattr(importlib.import_module(module), attr)().extract(src).to_json())
    factory = _FACTORIES.get(name)
    if factory is None:
        from dropmyinfo.adapters.outbound.extractors import defaults

        defaults.register_all()
        factory = _FACTORIES[name]
    return factory().extract(src).to_json()


class IsolatedRunner:
    def __init__(self, workers: int = 2, timeout_s: float = 120.0) -> None:
        self._workers = workers
        self._timeout = timeout_s
        self._lock = threading.Lock()
        self._pool = self._new_pool()

    def _new_pool(self) -> cf.ProcessPoolExecutor:
        return cf.ProcessPoolExecutor(
            max_workers=self._workers, mp_context=multiprocessing.get_context("spawn")
        )

    def _reset(self) -> None:
        with self._lock:
            old = self._pool
            self._pool = self._new_pool()
        for p in list(getattr(old, "_processes", {}).values()):
            p.terminate()
        old.shutdown(wait=False, cancel_futures=True)

    def run(self, extractor: Extractor, src: Source) -> NormalizedDocument:
        with self._lock:
            fut = self._pool.submit(_run_in_child, getattr(extractor, "factory_path", extractor.name), src)
        try:
            return NormalizedDocument.from_json(fut.result(timeout=self._timeout))
        except cf.TimeoutError as exc:
            self._reset()
            raise ExtractionError(
                "EXTRACT_CRASHED", "문서 처리 시간이 너무 오래 걸려 멈췄습니다.", retryable=True
            ) from exc
        except cf.process.BrokenProcessPool as exc:
            self._reset()
            raise ExtractionError(
                "EXTRACT_CRASHED", "문서 처리기가 비정상 종료했습니다.", retryable=True
            ) from exc

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
