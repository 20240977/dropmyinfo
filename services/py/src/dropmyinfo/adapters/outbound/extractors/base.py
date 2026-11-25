"""형식별 추출기 공통 인터페이스와 등록소 (NFR-MNT-001: 플러그인 구조)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from dropmyinfo.domain.document import NormalizedDocument


class ExtractionError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.retryable = retryable

    def __reduce__(self) -> tuple[object, tuple[object, ...]]:
        # 격리 프로세스에서 난 예외가 부모 프로세스로 넘어올 수 있게 한다
        return (ExtractionError, (self.code, self.message, self.retryable))


class EncryptedDocument(ExtractionError):
    def __init__(self) -> None:
        super().__init__("EXTRACT_ENCRYPTED", "암호가 걸린 문서입니다. 비밀번호를 입력하면 다시 처리합니다.")

    def __reduce__(self) -> tuple[object, tuple[object, ...]]:
        return (EncryptedDocument, ())


@dataclass(frozen=True)
class Source:
    path: Path
    mime: str
    ext: str
    filename: str
    password: str | None = None  # 메모리에서만 사용, 저장하지 않음 (FR-EXT-010)


class Extractor(Protocol):
    name: str
    version: str

    def can_handle(self, mime: str, ext: str) -> bool: ...

    def extract(self, src: Source) -> NormalizedDocument: ...


class ExtractorRegistry:
    def __init__(self, extractors: list[Extractor]) -> None:
        self._extractors = extractors

    def find(self, mime: str, ext: str) -> Extractor | None:
        for e in self._extractors:
            if e.can_handle(mime, ext.upper()):
                return e
        return None

    @property
    def names(self) -> list[str]:
        return [f"{e.name}@{e.version}" for e in self._extractors]
