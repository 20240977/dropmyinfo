"""자료 상세 뷰어 규칙 (Phase 16, NFR-SEC-008)."""

from __future__ import annotations

from dropmyinfo.domain.document import location_label
from dropmyinfo.domain.viewer import ViewerKind, original_delivery, viewer_kind


def test_viewer_kind_by_format() -> None:
    assert viewer_kind("PDF", "file") is ViewerKind.PDF
    assert viewer_kind("png", "file") is ViewerKind.IMAGE
    assert viewer_kind("DOCX", "file") is ViewerKind.DOCX
    assert viewer_kind("XLSX", "file") is ViewerKind.SHEET
    assert viewer_kind("CSV", "file") is ViewerKind.SHEET
    assert viewer_kind("PPTX", "file") is ViewerKind.SLIDES
    assert viewer_kind("TXT", "file") is ViewerKind.TEXT
    assert viewer_kind("MD", "markdown") is ViewerKind.TEXT
    assert viewer_kind("NOTE", "note") is ViewerKind.TEXT
    assert viewer_kind("URL", "url") is ViewerKind.WEB
    assert viewer_kind("ZIP", "file") is ViewerKind.UNSUPPORTED
    assert viewer_kind("EXE", "file") is ViewerKind.UNSUPPORTED


def test_only_safe_formats_are_inline() -> None:
    assert original_delivery("PDF", "a.pdf", False).inline
    assert original_delivery("PNG", "a.png", False).media_type == "image/png"
    assert original_delivery("TXT", "a.txt", False).media_type.startswith("text/plain")
    for ext in ("HTML", "SVG", "DOCX", "XLSX", "JS", "EXE"):
        d = original_delivery(ext, f"a.{ext.lower()}", False)
        assert not d.inline
        assert d.media_type == "application/octet-stream"
        assert d.content_disposition.startswith("attachment")


def test_download_forces_attachment() -> None:
    d = original_delivery("PDF", "a.pdf", True)
    assert not d.inline and d.content_disposition.startswith("attachment")


def test_korean_filename_rfc5987_and_no_header_injection() -> None:
    d = original_delivery("PDF", '과제/보고서 "최종";\r\n.pdf', False)
    assert "filename*=UTF-8''" in d.content_disposition
    assert "%EB%B3%B4" in d.content_disposition  # '보'
    assert "\r" not in d.content_disposition and "\n" not in d.content_disposition
    ascii_part = d.content_disposition.split('filename="')[1].split('"')[0]
    assert all(32 <= ord(c) < 127 for c in ascii_part)
    assert '"' not in ascii_part and ";" not in ascii_part


def test_location_labels_for_viewer_navigation() -> None:
    assert location_label({"type": "pdf_page", "page": 4}) == "PDF 4쪽"
    assert location_label({"type": "sheet_range", "sheet": "Sheet1", "range": "B12:D18"}) == "Sheet1!B12:D18"
    assert location_label({"type": "slide", "slide": 7, "part": "body"}) == "슬라이드 7"
