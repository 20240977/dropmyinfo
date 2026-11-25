"""PPTX 추출기: 슬라이드별 본문과 발표자 메모 (FR-EXT-006)."""

from __future__ import annotations

import zipfile

from pptx import Presentation
from pptx.exc import PackageNotFoundError

from dropmyinfo.adapters.outbound.extractors.base import ExtractionError, Source
from dropmyinfo.domain.document import Block, NormalizedDocument

OOXML_SLIDES = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def _shape_texts(shape: object) -> list[str]:
    out: list[str] = []
    if getattr(shape, "has_text_frame", False):
        text = shape.text_frame.text.strip()  # type: ignore[attr-defined]
        if text:
            out.append(text)
    if getattr(shape, "has_table", False):
        for row in shape.table.rows:  # type: ignore[attr-defined]
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                out.append(" | ".join(cells))
    for child in getattr(shape, "shapes", []) or []:  # 그룹 도형
        out.extend(_shape_texts(child))
    return out


class PptxExtractor:
    name = "pptx"
    version = "1.0.0"

    def can_handle(self, mime: str, ext: str) -> bool:
        return mime == OOXML_SLIDES or ext == "PPTX"

    def extract(self, src: Source) -> NormalizedDocument:
        try:
            prs = Presentation(str(src.path))
        except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
            raise ExtractionError(
                "EXTRACT_CORRUPTED", "PowerPoint 파일이 손상되어 읽을 수 없습니다."
            ) from exc
        blocks: list[Block] = []
        title: str | None = None
        for no, slide in enumerate(prs.slides, start=1):
            texts: list[str] = []
            slide_title = None
            if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
                slide_title = slide.shapes.title.text_frame.text.strip() or None
            for shape in slide.shapes:
                texts.extend(_shape_texts(shape))
            if texts:
                blocks.append(
                    Block(
                        "slide",
                        "\n".join(texts),
                        {"type": "slide", "slide": no, "part": "body"},
                        {"title": slide_title},
                    )
                )
            title = title or slide_title
            if slide.has_notes_slide:
                notes = (
                    slide.notes_slide.notes_text_frame.text.strip()
                    if slide.notes_slide.notes_text_frame
                    else ""
                )
                if notes:
                    blocks.append(Block("slide", notes, {"type": "slide", "slide": no, "part": "notes"}))
        return NormalizedDocument(
            blocks=tuple(blocks), title_hint=title, metadata={"slide_count": len(prs.slides)}
        )
