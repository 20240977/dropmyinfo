"""실제 형식 판별 (NFR-SEC-006): 매직 바이트 우선, ZIP 컨테이너는 확장자로 세분."""

from __future__ import annotations

import io
import zipfile

import pytest

from dropmyinfo.adapters.outbound.filetype import MagicFileTypeDetector


def _zip(entries: dict[str, str]) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in entries.items():
            z.writestr(k, v)
    return b.getvalue()


D = MagicFileTypeDetector()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("book.epub", "application/epub+zip"),
        ("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("a.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("a.zip", "application/zip"),
    ],
)
def test_generic_zip_is_refined_by_extension_not_guessed_as_word(name: str, expected: str) -> None:
    head = _zip({"mimetype": "application/epub+zip", "META-INF/container.xml": "<x/>"})[:4096]
    assert D.detect(head, name) == expected


def test_odf_with_stored_mimetype_is_detected_from_content() -> None:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", "<x/>")
    assert D.detect(b.getvalue()[:4096], "a.odt") == "application/vnd.oasis.opendocument.text"


def test_content_wins_over_extension() -> None:
    assert D.detect(b"%PDF-1.4\n", "a.txt") == "application/pdf"
    assert D.detect(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, "a.pdf") == "image/png"
    assert D.detect("한글 텍스트".encode(), "memo.md") == "text/markdown"
