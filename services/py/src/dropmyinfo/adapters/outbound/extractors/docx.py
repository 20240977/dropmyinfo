"""DOCX 추출기: 제목·문단·목록·표를 문서 순서대로 (FR-EXT-004)."""

from __future__ import annotations

import zipfile

import docx
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph

from dropmyinfo.adapters.outbound.extractors.base import ExtractionError, Source
from dropmyinfo.domain.document import Block, NormalizedDocument

OOXML_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _heading_level(p: Paragraph) -> int | None:
    name = (p.style.name if p.style is not None else "") or ""
    lowered = name.lower()
    if lowered == "title":
        return 1
    for prefix in ("heading ", "제목 "):
        if lowered.startswith(prefix):
            tail = lowered[len(prefix) :].strip()
            if tail.isdigit():
                return int(tail)
    return None


def _is_list(p: Paragraph) -> bool:
    name = ((p.style.name if p.style is not None else "") or "").lower()
    if "list" in name or "목록" in name:
        return True
    ppr = p._p.pPr
    return ppr is not None and ppr.numPr is not None


class DocxExtractor:
    name = "docx"
    version = "1.0.0"

    def can_handle(self, mime: str, ext: str) -> bool:
        return mime == OOXML_DOC or ext == "DOCX"

    def extract(self, src: Source) -> NormalizedDocument:
        try:
            d = docx.Document(str(src.path))
        except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as exc:
            raise ExtractionError("EXTRACT_CORRUPTED", "Word 문서가 손상되어 읽을 수 없습니다.") from exc
        blocks: list[Block] = []
        headings: list[tuple[int, str]] = []
        list_buf: list[str] = []
        title: str | None = None
        index = 0

        def loc() -> dict[str, object]:
            return {"type": "docx_block", "index": index, "heading_path": [h[1] for h in headings]}

        def flush_list() -> None:
            nonlocal index
            if list_buf:
                blocks.append(Block("list", "\n".join(list_buf), loc()))
                index += 1
                list_buf.clear()

        for child in d.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                p = Paragraph(child, d)
                text = p.text.strip()
                if not text:
                    continue
                level = _heading_level(p)
                if level is not None:
                    flush_list()
                    headings = [h for h in headings if h[0] < level] + [(level, text)]
                    title = title or text
                    blocks.append(Block("heading", text, loc(), {"level": level}))
                    index += 1
                elif _is_list(p):
                    list_buf.append(text)
                else:
                    flush_list()
                    blocks.append(Block("paragraph", text, loc()))
                    index += 1
            elif tag == "tbl":
                flush_list()
                table = Table(child, d)
                rows = [[c.text.strip() for c in row.cells] for row in table.rows]
                if not rows:
                    continue
                header, body = rows[0], rows[1:]
                lines = [" | ".join(header)] + [" | ".join(r) for r in body]
                blocks.append(Block("table", "\n".join(lines), loc(), {"header": header, "rows": body}))
                index += 1
        flush_list()
        props = d.core_properties
        meta = {k: v for k, v in {"author": props.author, "title": props.title}.items() if v}
        return NormalizedDocument(
            blocks=tuple(blocks),
            title_hint=props.title or title or next((b.text[:120] for b in blocks), None),
            metadata=meta,
        )
