"""Apache Tika 대체 추출기: 레거시 DOC·XLS·PPT, RTF, ODF, EPUB 등 (구현설계서 D-IMP-06)."""

from __future__ import annotations

import re

import httpx

from dropmyinfo.adapters.outbound.extractors.base import EncryptedDocument, ExtractionError, Source
from dropmyinfo.domain.document import Block, NormalizedDocument

TIKA_EXT = {"DOC", "XLS", "PPT", "RTF", "ODT", "ODS", "ODP", "EPUB", "PAGES", "KEY", "NUMBERS", "WPD", "HWP"}
TIKA_MIME_PREFIX = ("application/msword", "application/vnd.ms-", "application/rtf", "application/vnd.oasis")


class TikaExtractor:
    name = "tika"
    version = "3.0.0"

    def __init__(self, base_url: str, timeout_s: float = 120.0) -> None:
        self._url = base_url.rstrip("/")
        self._timeout = timeout_s

    def can_handle(self, mime: str, ext: str) -> bool:
        return ext in TIKA_EXT or mime.startswith(TIKA_MIME_PREFIX)

    def extract(self, src: Source) -> NormalizedDocument:
        try:
            with src.path.open("rb") as fh:
                r = httpx.put(
                    f"{self._url}/tika",
                    content=fh.read(),
                    headers={
                        "Accept": "text/plain; charset=UTF-8",
                        "Content-Type": src.mime or "application/octet-stream",
                    },
                    timeout=self._timeout,
                )
        except httpx.HTTPError as exc:
            raise ExtractionError(
                "EXTRACT_CRASHED", "문서 추출 서비스에 연결하지 못했습니다.", retryable=True
            ) from exc
        if r.status_code == 422 and "encrypt" in r.text.lower():
            raise EncryptedDocument()
        if r.status_code >= 400:
            raise ExtractionError(
                "EXTRACT_CORRUPTED", "문서를 읽지 못했습니다.", retryable=r.status_code >= 500
            )
        text = r.content.decode("utf-8", errors="replace")
        paras = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        blocks = tuple(Block("paragraph", p, {"type": "docx_block", "index": i}) for i, p in enumerate(paras))
        return NormalizedDocument(blocks=blocks, metadata={"via": "tika"})
