"""기본 처리기 목록. 자식 프로세스에서도 같은 목록을 이름으로 만든다."""

from __future__ import annotations

import os

from dropmyinfo.adapters.outbound.extractors.base import Extractor, ExtractorRegistry
from dropmyinfo.adapters.outbound.extractors.docx import DocxExtractor
from dropmyinfo.adapters.outbound.extractors.image import ImageExtractor
from dropmyinfo.adapters.outbound.extractors.isolation import register_factory
from dropmyinfo.adapters.outbound.extractors.pdf import PdfExtractor
from dropmyinfo.adapters.outbound.extractors.sheets import CsvExtractor, XlsxExtractor
from dropmyinfo.adapters.outbound.extractors.slides import PptxExtractor
from dropmyinfo.adapters.outbound.extractors.text import MarkdownExtractor, PlainTextExtractor
from dropmyinfo.adapters.outbound.extractors.tika import TikaExtractor


def tika_url() -> str:
    return os.environ.get("DMI_TIKA_URL", "http://tika:9998")


def pdf_max_pages() -> int:
    return int(os.environ.get("DMI_PDF_MAX_PAGES", "2000"))


def all_extractors() -> list[Extractor]:
    # 순서가 우선순위다: 전용 파서 → 일반 텍스트 → Tika 대체
    return [
        MarkdownExtractor(),
        PdfExtractor(max_pages=pdf_max_pages()),
        DocxExtractor(),
        XlsxExtractor(),
        CsvExtractor(),
        PptxExtractor(),
        ImageExtractor(),
        PlainTextExtractor(),
        TikaExtractor(tika_url()),
    ]


def register_all() -> None:
    register_factory("markdown", MarkdownExtractor)
    register_factory("pdf", lambda: PdfExtractor(max_pages=pdf_max_pages()))
    register_factory("docx", DocxExtractor)
    register_factory("xlsx", XlsxExtractor)
    register_factory("csv", CsvExtractor)
    register_factory("pptx", PptxExtractor)
    register_factory("image", ImageExtractor)
    register_factory("text", PlainTextExtractor)
    register_factory("tika", lambda: TikaExtractor(tika_url()))


def default_registry() -> ExtractorRegistry:
    register_all()
    return ExtractorRegistry(all_extractors())
