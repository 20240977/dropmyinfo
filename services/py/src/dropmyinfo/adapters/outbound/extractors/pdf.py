"""PDF 추출기: 페이지별 텍스트와 위치, 암호 감지, OCR 필요 페이지 표시 (FR-EXT-001·002·010)."""

from __future__ import annotations

import re
from pathlib import Path

import pypdfium2 as pdfium

from dropmyinfo.adapters.outbound.extractors.base import EncryptedDocument, ExtractionError, Source
from dropmyinfo.domain.document import Block, NormalizedDocument

MIN_TEXT_CHARS = 20  # 이보다 짧은 페이지는 스캔 페이지로 보고 OCR 대상으로 둔다


def _split_paragraphs(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = re.split(r"\n\s*\n", text)
    return [re.sub(r"[ \t]+", " ", p).strip() for p in parts if p.strip()]


class PdfExtractor:
    name = "pdf"
    version = "1.0.0"

    def __init__(self, max_pages: int = 2000) -> None:
        self._max_pages = max_pages

    def can_handle(self, mime: str, ext: str) -> bool:
        return mime == "application/pdf" or ext == "PDF"

    def _open(self, src: Source) -> pdfium.PdfDocument:
        try:
            return pdfium.PdfDocument(str(src.path), password=src.password)
        except pdfium.PdfiumError as exc:
            msg = str(exc).lower()
            if "password" in msg:
                raise EncryptedDocument() from exc
            raise ExtractionError("EXTRACT_CORRUPTED", "PDF 파일이 손상되어 읽을 수 없습니다.") from exc

    def extract(self, src: Source) -> NormalizedDocument:
        doc = self._open(src)
        try:
            total = len(doc)
            limit = min(total, self._max_pages)
            blocks: list[Block] = []
            needs_ocr: list[int] = []
            blank = 0
            warnings: list[str] = []
            for idx in range(limit):
                page_no = idx + 1
                try:
                    page = doc[idx]
                    textpage = page.get_textpage()
                    text = textpage.get_text_range()
                    textpage.close()
                    paras = _split_paragraphs(text)
                    short = sum(len(p) for p in paras) < MIN_TEXT_CHARS
                    # 그려진 것이 하나도 없는 빈 쪽은 OCR하지 않는다(빈 쪽 수천 장으로 OCR을 붙잡는 파일 방지, Phase 43)
                    empty = short and next(iter(page.get_objects(max_depth=1)), None) is None
                    page.close()
                except pdfium.PdfiumError:
                    warnings.append(f"{page_no}쪽을 읽지 못했습니다.")
                    continue
                if empty:
                    blank += 1
                elif short:
                    needs_ocr.append(page_no)
                for p in paras:
                    blocks.append(Block("paragraph", p, {"type": "pdf_page", "page": page_no}))
            if total > limit:
                warnings.append(f"전체 {total}쪽 중 앞 {limit}쪽만 처리했습니다.")
            meta = {k: v for k, v in (doc.get_metadata_dict() or {}).items() if v}
            title = meta.get("Title") or next((b.text.split("\n")[0][:120] for b in blocks), None)
            return NormalizedDocument(
                blocks=tuple(blocks),
                title_hint=title,
                metadata={
                    "page_count": total,
                    "blank_pages": blank,
                    **{k.lower(): v for k, v in meta.items()},
                },
                needs_ocr_pages=tuple(needs_ocr),
                warnings=tuple(warnings),
            )
        finally:
            doc.close()


def render_pdf_page(
    path: Path, page_no: int, out: Path, width: int = 480, password: str | None = None
) -> Path:
    """미리보기·썸네일용 페이지 이미지."""
    doc = pdfium.PdfDocument(str(path), password=password)
    try:
        page = doc[page_no - 1]
        scale = width / max(page.get_width(), 1)
        image = page.render(scale=scale).to_pil()
        out.parent.mkdir(parents=True, exist_ok=True)
        image.save(out, "PNG", optimize=True)
        page.close()
        return out
    finally:
        doc.close()
