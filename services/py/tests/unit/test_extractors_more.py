"""처리기 2: XLSX·CSV·PPTX·Tika, 안전 검사, 격리 실행 (Phase 12, FR-EXT-005·006, NFR-SEC-007)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import httpx
import openpyxl
import pytest
from pptx import Presentation
from pptx.util import Inches

from dropmyinfo.adapters.outbound.extractors.base import EncryptedDocument, ExtractionError, Source
from dropmyinfo.adapters.outbound.extractors.defaults import default_registry
from dropmyinfo.adapters.outbound.extractors.isolation import IsolatedRunner
from dropmyinfo.adapters.outbound.extractors.safety import UnsafeFile, check_file
from dropmyinfo.adapters.outbound.extractors.sheets import CsvExtractor, XlsxExtractor
from dropmyinfo.adapters.outbound.extractors.slides import PptxExtractor
from dropmyinfo.adapters.outbound.extractors.tika import TikaExtractor
from dropmyinfo.domain.document import location_label
from tests.unit.slow_extractor import Crash, Echo, Slow


def src(p: Path, mime: str = "") -> Source:
    return Source(path=p, mime=mime, ext=p.suffix.lstrip(".").upper(), filename=p.name)


def test_xlsx_sheets_ranges_and_merged_cells(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "과제"
    ws.append(["항목", "마감일", "담당"])
    ws.append(["과제1", "11월 20일", "김"])
    ws.append(["과제2", "12월 3일", None])
    ws.merge_cells("C2:C3")
    ws2 = wb.create_sheet("통계")
    ws2.append(["월", "값"])
    for i in range(1, 121):
        ws2.append([i, i * 2])
    p = tmp_path / "일정.xlsx"
    wb.save(p)
    doc = XlsxExtractor().extract(src(p))
    first = doc.blocks[0]
    assert first.location == {"type": "sheet_range", "sheet": "과제", "range": "A2:C3"}
    assert first.text == "항목 | 마감일 | 담당\n과제1 | 11월 20일 | 김\n과제2 | 12월 3일 | 김"
    assert location_label(first.location) == "과제!A2:C3"
    stats = [b for b in doc.blocks if b.location["sheet"] == "통계"]
    assert [b.location["range"] for b in stats] == ["A2:B51", "A52:B101", "A102:B121"]
    assert all(b.text.startswith("월 | 값") for b in stats)  # 헤더 반복
    assert doc.metadata["sheet_names"] == ["과제", "통계"]


def test_xlsx_from_extensionless_blob_path(tmp_path: Path) -> None:
    """보관 원본은 sha256 이름이라 확장자가 없다 (Phase 16 실서비스에서 발견한 회귀)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["a", "b"])
    ws.append([1, 2])
    p = tmp_path / ("e" * 64)
    wb.save(tmp_path / "x.xlsx")
    (tmp_path / "x.xlsx").rename(p)
    s = Source(path=p, mime="", ext="XLSX", filename="x.xlsx")
    assert XlsxExtractor().extract(s).blocks[0].text == "a | b\n1 | 2"
    pr = Presentation()
    pr.slides.add_slide(pr.slide_layouts[5]).shapes.title.text = "t"
    pp = tmp_path / ("f" * 64)
    pr.save(str(pp))
    assert PptxExtractor().extract(Source(path=pp, mime="", ext="PPTX", filename="x.pptx")).blocks


def test_csv_encodings_and_delimiters(tmp_path: Path) -> None:
    p = tmp_path / "점수.csv"
    p.write_bytes("이름;점수\n홍길동;90\n".encode("cp949"))
    doc = CsvExtractor().extract(src(p, "text/csv"))
    assert doc.blocks[0].text == "이름 | 점수\n홍길동 | 90"
    assert doc.blocks[0].location["sheet"] == "점수"


def test_pptx_slides_and_notes(tmp_path: Path) -> None:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "프로젝트 소개"
    s1.placeholders[1].text = "소켓 서버 설계"
    s1.notes_slide.notes_text_frame.text = "발표 때 데모를 보여준다"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "일정"
    tbl = s2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    tbl.cell(0, 0).text, tbl.cell(0, 1).text = "단계", "날짜"
    tbl.cell(1, 0).text, tbl.cell(1, 1).text = "구현", "12월"
    p = tmp_path / "발표.pptx"
    prs.save(str(p))
    doc = PptxExtractor().extract(src(p))
    assert [(b.location["slide"], b.location["part"]) for b in doc.blocks] == [
        (1, "body"),
        (1, "notes"),
        (2, "body"),
    ]
    assert "소켓 서버 설계" in doc.blocks[0].text
    assert doc.blocks[1].text == "발표 때 데모를 보여준다"
    assert "단계 | 날짜" in doc.blocks[2].text
    assert doc.title_hint == "프로젝트 소개"
    assert location_label(doc.blocks[1].location) == "슬라이드 1 발표자 메모"


def test_tika_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = tmp_path / "old.doc"
    p.write_bytes(b"\xd0\xcf\x11\xe0 legacy")

    def fake_put(url: str, **kw: object) -> httpx.Response:
        assert url == "http://tika:9998/tika"
        return httpx.Response(200, content="첫 문단\n\n둘째 문단".encode())

    monkeypatch.setattr(httpx, "put", fake_put)
    t = TikaExtractor("http://tika:9998")
    assert t.can_handle("application/msword", "DOC")
    doc = t.extract(src(p, "application/msword"))
    assert [b.text for b in doc.blocks] == ["첫 문단", "둘째 문단"]

    monkeypatch.setattr(
        httpx, "put", lambda url, **kw: httpx.Response(422, text="EncryptedDocumentException")
    )
    with pytest.raises(EncryptedDocument):
        t.extract(src(p, "application/msword"))

    def down(url: str, **kw: object) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(httpx, "put", down)
    with pytest.raises(ExtractionError) as e:
        t.extract(src(p, "application/msword"))
    assert e.value.retryable


def test_registry_prefers_dedicated_parsers() -> None:
    reg = default_registry()
    assert reg.find("application/zip", "DOCX").name == "docx"  # type: ignore[union-attr]
    assert reg.find("text/plain", "MD").name == "markdown"  # type: ignore[union-attr]
    assert reg.find("text/plain", "CSV").name == "csv"  # type: ignore[union-attr]
    assert reg.find("application/msword", "DOC").name == "tika"  # type: ignore[union-attr]
    assert reg.find("image/png", "PNG").name == "image"  # type: ignore[union-attr]  # 글자는 OCR 단계가 읽는다


def test_safety_blocks_disguised_executable_and_zip_bomb(tmp_path: Path) -> None:
    exe = tmp_path / "보고서.pdf"
    exe.write_bytes(b"MZ\x90\x00" + b"\x00" * 100)
    with pytest.raises(UnsafeFile):
        check_file(exe, "PDF")

    bomb = tmp_path / "bomb.docx"
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"\x00" * (60 * 1024 * 1024))
    with pytest.raises(UnsafeFile, match="압축 폭탄"):
        check_file(bomb, "DOCX")

    slip = tmp_path / "slip.xlsx"
    with zipfile.ZipFile(slip, "w") as z:
        z.writestr("../../evil.txt", "x")
    with pytest.raises(UnsafeFile, match="상위 경로"):
        check_file(slip, "XLSX")

    ok = tmp_path / "ok.txt"
    ok.write_text("정상", encoding="utf-8")
    check_file(ok, "TXT")


def test_isolated_runner_success_timeout_and_crash(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("격리 실행", encoding="utf-8")
    runner = IsolatedRunner(workers=1, timeout_s=8)
    try:
        assert runner.run(Echo(), src(f)).blocks[0].text == "격리 실행"
        quick = IsolatedRunner(workers=1, timeout_s=3)
        with pytest.raises(ExtractionError, match="오래"):
            quick.run(Slow(), src(f))
        quick.close()
        with pytest.raises(ExtractionError, match="비정상"):
            runner.run(Crash(), src(f))
        # 비정상 종료 뒤에도 다시 쓸 수 있다
        assert runner.run(Echo(), src(f)).blocks[0].text == "격리 실행"
    finally:
        runner.close()


def test_extraction_errors_survive_process_boundary(tmp_path: Path) -> None:
    import pickle

    from reportlab.pdfgen import canvas

    from dropmyinfo.adapters.outbound.extractors.pdf import PdfExtractor

    e = pickle.loads(pickle.dumps(EncryptedDocument()))
    assert isinstance(e, EncryptedDocument) and e.code == "EXTRACT_ENCRYPTED"
    e2 = pickle.loads(pickle.dumps(ExtractionError("EXTRACT_CORRUPTED", "손상", True)))
    assert (e2.code, e2.message, e2.retryable) == ("EXTRACT_CORRUPTED", "손상", True)

    p = tmp_path / "locked.pdf"
    c = canvas.Canvas(str(p), encrypt="pw")
    c.drawString(72, 800, "secret text")
    c.showPage()
    c.save()
    runner = IsolatedRunner(workers=1, timeout_s=30)
    try:
        with pytest.raises(EncryptedDocument):
            runner.run(PdfExtractor(), src(p, "application/pdf"))
        unlocked = Source(path=p, mime="application/pdf", ext="PDF", filename=p.name, password="pw")
        assert "secret text" in runner.run(PdfExtractor(), unlocked).blocks[0].text
    finally:
        runner.close()
