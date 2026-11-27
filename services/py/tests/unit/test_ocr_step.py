"""OCR 단계: 이미지·스캔 PDF 쪽만 처리, 재시도 방법, 낮은 신뢰도, 서비스 장애 (Phase 13)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from dropmyinfo.adapters.inbound.worker.steps import OcrStep, ocr_path, save_doc
from dropmyinfo.adapters.outbound.blobstore.filesystem import FileSystemBlobStore
from dropmyinfo.adapters.outbound.extractors.base import ExtractionError, Source
from dropmyinfo.adapters.outbound.extractors.image import ImageExtractor, make_thumbnail
from dropmyinfo.adapters.outbound.ocr.client import OcrUnavailable
from dropmyinfo.application.ports.pipeline import JobInfo, Outcome, StepContext, StepError
from dropmyinfo.domain.document import NormalizedDocument, location_label


class FakeOcr:
    def __init__(self, conf: float = 92.0, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.conf = conf
        self.fail = fail

    def ocr(
        self, image: bytes, *, enhance: bool = False, psm: int = 4, langs: str = "kor+eng"
    ) -> dict[str, Any]:
        if self.fail:
            raise OcrUnavailable("down")
        self.calls.append({"bytes": len(image), "enhance": enhance, "psm": psm})
        return {
            "mean_conf": self.conf,
            "regions": [{"text": "보라색 화장품 브랜드 사례", "bbox": [1, 2, 3, 4], "conf": self.conf}],
        }


def job_for(sha: str, ext: str) -> JobInfo:
    return JobInfo(
        id=uuid4(), item_id=uuid4(), version_id=uuid4(), kind="ingest", state="running", current_step="ocr",
        attempt_count=1, options={}, processing_state="EXTRACTING", ai_state="AI_NOT_REQUESTED", item_kind="file",
        ext=ext, mime="", blob_sha256=sha, original_name=f"a.{ext.lower()}",
    )  # fmt: skip


def setup(
    tmp_path: Path, data: bytes, ext: str, doc: NormalizedDocument
) -> tuple[JobInfo, FileSystemBlobStore]:
    blobs = FileSystemBlobStore(tmp_path)
    sha = blobs.put([data]).sha256
    job = job_for(sha, ext)
    save_doc(tmp_path / "normalized" / str(job.version_id) / "extract.json", doc)
    return job, blobs


def png_bytes() -> bytes:
    import io

    buf = io.BytesIO()
    Image.new("RGB", (300, 80), "white").save(buf, "PNG")
    return buf.getvalue()


def test_image_extractor_and_thumbnail(tmp_path: Path) -> None:
    p = tmp_path / "shot.png"
    p.write_bytes(png_bytes())
    doc = ImageExtractor().extract(Source(p, "image/png", "PNG", "shot.png"))
    assert doc.needs_ocr_pages == (1,) and doc.metadata["width"] == 300
    assert make_thumbnail(p, tmp_path / "t.png").exists()
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"\x89PNG broken")
    with pytest.raises(ExtractionError):
        ImageExtractor().extract(Source(bad, "image/png", "PNG", "bad.png"))


def test_image_ocr_regions_saved(tmp_path: Path) -> None:
    job, blobs = setup(
        tmp_path, png_bytes(), "PNG", NormalizedDocument((), metadata={"image": True}, needs_ocr_pages=(1,))
    )
    ocr = FakeOcr()
    res = OcrStep(ocr, blobs, tmp_path / "normalized")(StepContext(job, "ocr", {}))  # type: ignore[arg-type]
    assert res.outcome is Outcome.OK and res.output_ref["regions"] == 1
    saved = NormalizedDocument.from_json(ocr_path(tmp_path / "normalized", job.version_id).read_text("utf-8"))
    assert saved.blocks[0].text == "보라색 화장품 브랜드 사례"
    assert location_label(saved.blocks[0].location) == "이미지 OCR"
    assert ocr.calls[0]["psm"] == 4 and not ocr.calls[0]["enhance"]


def test_pdf_ocr_only_pages_without_text(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(pdf))
    for _ in range(3):
        c.showPage()
    c.save()
    job, blobs = setup(tmp_path, pdf.read_bytes(), "PDF", NormalizedDocument((), needs_ocr_pages=(1, 3)))
    ocr = FakeOcr()
    OcrStep(ocr, blobs, tmp_path / "normalized")(StepContext(job, "ocr", {}))  # type: ignore[arg-type]
    assert len(ocr.calls) == 2
    saved = NormalizedDocument.from_json(ocr_path(tmp_path / "normalized", job.version_id).read_text("utf-8"))
    assert [b.location["page"] for b in saved.blocks] == [1, 3]
    assert location_label(saved.blocks[0].location) == "PDF 1쪽"


def test_pdf_ocr_stops_at_page_cap_with_warning(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(pdf))
    for _ in range(5):
        c.showPage()
    c.save()
    job, blobs = setup(
        tmp_path, pdf.read_bytes(), "PDF", NormalizedDocument((), needs_ocr_pages=(1, 2, 3, 4, 5))
    )
    ocr = FakeOcr()
    res = OcrStep(ocr, blobs, tmp_path / "normalized", max_pages=2)(StepContext(job, "ocr", {}))  # type: ignore[arg-type]
    assert len(ocr.calls) == 2
    assert res.outcome is Outcome.PARTIAL
    assert any("앞 2쪽만" in w for w in res.warnings)


def test_skip_when_not_needed_and_retry_methods(tmp_path: Path) -> None:
    job, blobs = setup(tmp_path, b"text", "TXT", NormalizedDocument(()))
    assert (
        OcrStep(FakeOcr(), blobs, tmp_path / "normalized")(StepContext(job, "ocr", {})).outcome
        is Outcome.SKIP
    )  # type: ignore[arg-type]

    job, blobs = setup(
        tmp_path, png_bytes(), "PNG", NormalizedDocument((), metadata={"image": True}, needs_ocr_pages=(1,))
    )
    ocr = FakeOcr()
    step = OcrStep(ocr, blobs, tmp_path / "normalized")  # type: ignore[arg-type]
    step(StepContext(job, "ocr", {"retry_method": "enhance"}))
    step(StepContext(job, "ocr", {"retry_method": "layout"}))
    assert [c["enhance"] for c in ocr.calls] == [True, False]
    assert [c["psm"] for c in ocr.calls] == [4, 3]
    assert step(StepContext(job, "ocr", {"retry_method": "skip"})).outcome is Outcome.SKIP


def test_low_confidence_is_partial_and_service_down_is_retryable(tmp_path: Path) -> None:
    job, blobs = setup(
        tmp_path, png_bytes(), "PNG", NormalizedDocument((), metadata={"image": True}, needs_ocr_pages=(1,))
    )
    res = OcrStep(FakeOcr(conf=21), blobs, tmp_path / "normalized")(StepContext(job, "ocr", {}))  # type: ignore[arg-type]
    assert res.outcome is Outcome.PARTIAL and res.warnings
    with pytest.raises(StepError) as e:
        OcrStep(FakeOcr(fail=True), blobs, tmp_path / "normalized")(StepContext(job, "ocr", {}))  # type: ignore[arg-type]
    assert e.value.code == "OCR_FAILED" and e.value.retryable
