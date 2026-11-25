"""처리 단계 처리기(어댑터): 추출기 등록소·저장소를 써서 각 단계를 수행한다 (구현설계서 10.1)."""

from __future__ import annotations

import contextlib
from pathlib import Path

from dropmyinfo.adapters.outbound.extractors.base import (
    EncryptedDocument,
    ExtractionError,
    ExtractorRegistry,
    Source,
)
from dropmyinfo.adapters.outbound.extractors.isolation import IsolatedRunner
from dropmyinfo.adapters.outbound.extractors.pdf import render_pdf_page
from dropmyinfo.adapters.outbound.extractors.safety import UnsafeFile, check_file
from dropmyinfo.application.ports.blob_store import BlobStore
from dropmyinfo.application.ports.pipeline import Outcome, StepContext, StepError, StepResult
from dropmyinfo.domain.document import NormalizedDocument


def extract_path(normalized_dir: Path, version_id: object) -> Path:
    return normalized_dir / str(version_id) / "extract.json"


def load_extracted(normalized_dir: Path, version_id: object) -> NormalizedDocument | None:
    p = extract_path(normalized_dir, version_id)
    return NormalizedDocument.from_json(p.read_text(encoding="utf-8")) if p.is_file() else None


def save_doc(path: Path, doc: NormalizedDocument) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(doc.to_json(), encoding="utf-8")
    tmp.replace(path)


class ExtractStep:
    """형식별 추출 → 공통 문서 모델(JSON)로 저장. 원본은 읽기만 한다."""

    def __init__(
        self,
        registry: ExtractorRegistry,
        blobs: BlobStore,
        normalized_dir: Path,
        previews_dir: Path,
        runner: IsolatedRunner | None = None,
    ) -> None:
        self._runner = runner
        self._registry = registry
        self._blobs = blobs
        self._normalized = normalized_dir
        self._previews = previews_dir
        self.version = "extract:" + ",".join(registry.names)

    def __call__(self, ctx: StepContext) -> StepResult:
        job = ctx.job
        if not job.blob_sha256 or not self._blobs.exists(job.blob_sha256):
            raise StepError(
                "EXTRACT_CORRUPTED",
                "원본 파일을 찾을 수 없습니다. 무결성 검사를 실행하세요.",
                retryable=False,
            )
        path = self._blobs.path_of(job.blob_sha256)
        try:
            check_file(path, job.ext)
        except UnsafeFile as unsafe:
            return StepResult(Outcome.QUARANTINED, {"reason": unsafe.reason})
        extractor = self._registry.find(job.mime, job.ext)
        out = extract_path(self._normalized, job.version_id)
        if extractor is None:
            save_doc(out, NormalizedDocument(blocks=(), metadata={"unsupported": True}))
            return StepResult(Outcome.UNSUPPORTED, {"path": str(out), "blocks": 0})
        src = Source(
            path=self._blobs.path_of(job.blob_sha256),
            mime=job.mime,
            ext=job.ext,
            filename=job.original_name,
            password=ctx.options.get("password"),
        )
        try:
            doc = self._runner.run(extractor, src) if self._runner else extractor.extract(src)
        except EncryptedDocument:
            return StepResult(Outcome.NEEDS_PASSWORD)
        except ExtractionError as err:
            raise StepError(err.code, err.message, err.retryable) from err
        save_doc(out, doc)
        if extractor.name == "pdf":
            with contextlib.suppress(Exception):
                render_pdf_page(
                    src.path, 1, self._previews / job.blob_sha256 / "thumb.png", password=src.password
                )
        outcome = Outcome.PARTIAL if doc.warnings and doc.blocks else Outcome.OK
        return StepResult(
            outcome,
            {
                "path": str(out),
                "blocks": len(doc.blocks),
                "needs_ocr_pages": list(doc.needs_ocr_pages),
                "extractor": f"{extractor.name}@{extractor.version}",
            },
            warnings=doc.warnings,
        )
