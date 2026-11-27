"""처리기 1: TXT·Markdown·PDF·DOCX (Phase 11, FR-EXT-001·004·007·011)."""

from __future__ import annotations

from pathlib import Path

import docx
import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from dropmyinfo.adapters.outbound.extractors.base import ExtractionError, Source
from dropmyinfo.adapters.outbound.extractors.docx import DocxExtractor
from dropmyinfo.adapters.outbound.extractors.pdf import PdfExtractor, render_pdf_page
from dropmyinfo.adapters.outbound.extractors.text import MarkdownExtractor, PlainTextExtractor, decode_text
from dropmyinfo.domain.document import NormalizedDocument, location_label


def src(p: Path, mime: str = "", ext: str | None = None) -> Source:
    return Source(path=p, mime=mime, ext=ext or p.suffix.lstrip(".").upper(), filename=p.name)


def test_decode_handles_bom_utf16_and_cp949() -> None:
    assert decode_text("﻿안녕".encode()) == "안녕"
    assert decode_text("안녕하세요".encode("utf-16")) == "안녕하세요"
    assert (
        decode_text("네트워크 프로그래밍 과제 안내문입니다".encode("cp949"))
        == "네트워크 프로그래밍 과제 안내문입니다"
    )


def test_plain_text_paragraphs_keep_line_locations(tmp_path: Path) -> None:
    p = tmp_path / "a.txt"
    p.write_text("첫 문단\n이어짐\n\n\n둘째 문단\n", encoding="utf-8")
    doc = PlainTextExtractor().extract(src(p, "text/plain"))
    assert [(b.text, b.location["start"], b.location["end"]) for b in doc.blocks] == [
        ("첫 문단\n이어짐", 1, 2),
        ("둘째 문단", 5, 5),
    ]
    assert location_label(doc.blocks[1].location) == "5행"


def test_markdown_structure(tmp_path: Path) -> None:
    p = tmp_path / "회의록.md"
    p.write_text(
        "# 회의록\n\n## 결정 사항\n- 소켓 서버 구현\n- 마감 12월 3일\n\n본문 문단입니다.\n\n```python\nprint('hi')\n```\n",
        encoding="utf-8",
    )
    ext = MarkdownExtractor()
    assert ext.can_handle("text/plain", "MD") and ext.can_handle("text/markdown", "NOTE")
    doc = ext.extract(src(p, "text/markdown"))
    kinds = [b.block_type for b in doc.blocks]
    assert kinds == ["heading", "heading", "list", "paragraph", "code"]
    assert doc.title_hint == "회의록"
    assert doc.blocks[2].text == "소켓 서버 구현\n마감 12월 3일"
    assert doc.blocks[2].extra == {"heading_path": ["회의록", "결정 사항"]}
    assert doc.blocks[4].extra and doc.blocks[4].extra["lang"] == "python"


def make_pdf(path: Path, pages: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    for text in pages:
        y = 800
        if text == "[scan]":  # 글자 없이 그림만 있는 쪽(스캔본 흉내)
            c.rect(72, 300, 400, 400, fill=1)
            text = ""
        for line in text.split("\n"):
            c.drawString(72, y, line)
            y -= 16
        c.showPage()
    c.save()


def test_pdf_pages_and_ocr_candidates(tmp_path: Path) -> None:
    p = tmp_path / "assignment.pdf"
    make_pdf(
        p,
        [
            "Network programming assignment\nImplement a TCP socket server.",
            "[scan]",
            "Deadline: December 3",
            "",
        ],
    )
    doc = PdfExtractor().extract(src(p, "application/pdf"))
    assert {b.location["page"] for b in doc.blocks} == {1, 3}
    # 그림만 있는 2쪽은 OCR 대상, 아무것도 없는 4쪽은 빈 쪽이라 건너뛴다 (Phase 43)
    assert doc.needs_ocr_pages == (2,)
    assert doc.metadata["blank_pages"] == 1
    assert doc.metadata["page_count"] == 4
    assert location_label(doc.blocks[0].location) == "PDF 1쪽"
    thumb = render_pdf_page(p, 1, tmp_path / "thumb.png")
    assert thumb.stat().st_size > 100


def test_pdf_with_thousands_of_blank_pages_needs_no_ocr(tmp_path: Path) -> None:
    p = tmp_path / "blank.pdf"
    c = canvas.Canvas(str(p), pagesize=A4)
    for _ in range(1500):
        c.showPage()
    c.save()
    doc = PdfExtractor().extract(src(p, "application/pdf"))
    assert doc.needs_ocr_pages == ()
    assert doc.metadata["blank_pages"] == 1500


def test_pdf_page_limit_warns(tmp_path: Path) -> None:
    p = tmp_path / "long.pdf"
    make_pdf(p, [f"page {i} text content long enough" for i in range(5)])
    doc = PdfExtractor(max_pages=2).extract(src(p, "application/pdf"))
    assert {b.location["page"] for b in doc.blocks} == {1, 2}
    assert doc.warnings


def test_corrupted_pdf(tmp_path: Path) -> None:
    p = tmp_path / "bad.pdf"
    p.write_bytes(b"%PDF-1.4 garbage")
    with pytest.raises(ExtractionError) as e:
        PdfExtractor().extract(src(p, "application/pdf"))
    assert e.value.code == "EXTRACT_CORRUPTED"


def test_docx_order_headings_lists_tables(tmp_path: Path) -> None:
    d = docx.Document()
    d.add_heading("과제 안내", level=1)
    d.add_paragraph("네트워크 프로그래밍 과제입니다.")
    d.add_heading("요구 사항", level=2)
    d.add_paragraph("TCP 서버", style="List Bullet")
    d.add_paragraph("UDP 클라이언트", style="List Bullet")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "항목", "마감일"
    t.cell(1, 0).text, t.cell(1, 1).text = "과제2", "12월 3일"
    d.add_paragraph("끝.")
    p = tmp_path / "안내.docx"
    d.save(str(p))
    doc = DocxExtractor().extract(src(p, ext="DOCX"))
    assert [b.block_type for b in doc.blocks] == [
        "heading",
        "paragraph",
        "heading",
        "list",
        "table",
        "paragraph",
    ]
    assert doc.blocks[3].text == "TCP 서버\nUDP 클라이언트"
    assert doc.blocks[4].text == "항목 | 마감일\n과제2 | 12월 3일"
    assert doc.blocks[4].location["heading_path"] == ["과제 안내", "요구 사항"]
    assert location_label(doc.blocks[4].location) == "과제 안내 > 요구 사항"


def test_docx_corrupted(tmp_path: Path) -> None:
    p = tmp_path / "bad.docx"
    p.write_bytes(b"PK\x03\x04 broken")
    with pytest.raises(ExtractionError):
        DocxExtractor().extract(src(p, ext="DOCX"))


def test_document_json_roundtrip(tmp_path: Path) -> None:
    p = tmp_path / "a.md"
    p.write_text("# 제목\n본문", encoding="utf-8")
    doc = MarkdownExtractor().extract(src(p))
    assert NormalizedDocument.from_json(doc.to_json()) == doc
