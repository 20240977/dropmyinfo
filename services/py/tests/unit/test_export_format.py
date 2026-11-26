"""내보내기 형식 (Phase 37): 안전한 이름, Markdown 변환, sha256sum 형식 매니페스트."""

from __future__ import annotations

from dropmyinfo.domain.export import (
    blocks_to_markdown,
    manifest_text,
    original_name,
    parse_manifest,
    safe_base,
)

IID = "0123456789abcdef"


def test_safe_names() -> None:
    assert safe_base("과제/최종:버전?", IID) == "과제_최종_버전__01234567"
    assert safe_base("CON", IID).startswith("_CON")
    assert safe_base("", IID) == "자료_01234567"
    assert original_name("보고서", IID, "a/b/보고서.PDF", "PDF") == "보고서_01234567.PDF"
    assert original_name("메모", IID, "직접 작성한 메모", "NOTE") == "메모_01234567.md"
    assert "/" not in original_name("../../x", IID, "../../x.txt", "TXT")


def test_markdown_has_location_headings() -> None:
    md = blocks_to_markdown(
        "과제",
        [
            {"location": {"type": "pdf_page", "page": 1}, "text": "첫 쪽"},
            {"location": {"type": "pdf_page", "page": 1}, "text": "같은 쪽"},
            {"location": {"type": "pdf_page", "page": 2}, "text": "둘째 쪽"},
        ],
    )
    assert md.startswith("# 과제\n") and md.count("## 1쪽") == 1 and "## 2쪽" in md


def test_manifest_round_trip() -> None:
    entries = {"originals/a.pdf": "a" * 64, "metadata.json": "b" * 64}
    text = manifest_text(entries)
    assert text.splitlines()[0] == f"{'b' * 64}  metadata.json"  # 경로 순, 두 칸 공백(sha256sum -c 형식)
    assert parse_manifest(text) == entries
