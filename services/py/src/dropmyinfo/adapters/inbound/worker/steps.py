"""처리 단계 처리기(어댑터): 추출기 등록소·저장소를 써서 각 단계를 수행한다 (구현설계서 10.1)."""

from __future__ import annotations

import contextlib
import logging
import tempfile
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from dropmyinfo.adapters.outbound.extractors.base import (
    EncryptedDocument,
    ExtractionError,
    ExtractorRegistry,
    Source,
)
from dropmyinfo.adapters.outbound.extractors.image import make_thumbnail
from dropmyinfo.adapters.outbound.extractors.isolation import IsolatedRunner
from dropmyinfo.adapters.outbound.extractors.pdf import PdfExtractor, render_pdf_page
from dropmyinfo.adapters.outbound.extractors.safety import UnsafeFile, check_file
from dropmyinfo.adapters.outbound.ocr.client import OcrClient, OcrUnavailable
from dropmyinfo.adapters.outbound.secrets_client import SecretFetcher
from dropmyinfo.adapters.outbound.web.content import html_document, youtube_document, youtube_id, youtube_info
from dropmyinfo.adapters.outbound.web.fetcher import FetchFailed, FetchResult, UrlBlocked, fetch
from dropmyinfo.application.ports.blob_store import BlobStore
from dropmyinfo.application.ports.embedding import (
    EmbeddingModelMissing,
    EmbeddingProvider,
    EmbeddingUnavailable,
)
from dropmyinfo.application.ports.pipeline import Outcome, StepContext, StepError, StepResult
from dropmyinfo.domain.chunking import Chunk, chunk_blocks
from dropmyinfo.domain.document import Block, NormalizedDocument
from dropmyinfo.domain.sensitivity import is_sensitive
from dropmyinfo.domain.summary import EMPTY_SUMMARY, local_summary

_rel_log = logging.getLogger("dropmyinfo.relations")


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
        secrets: SecretFetcher | None = None,
    ) -> None:
        self._runner = runner
        self._secrets = secrets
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
        if ctx.options.get("needs_secret") and "password" not in ctx.options:
            password = self._secrets.take_password(job.id) if self._secrets else None
            if not password:
                return StepResult(Outcome.NEEDS_PASSWORD)
            ctx.options["password"] = password  # 이번 실행 메모리에서만 쓴다 (OCR 단계도 사용)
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
        thumb = self._previews / job.blob_sha256 / "thumb.png"
        if extractor.name == "image":
            with contextlib.suppress(Exception):
                make_thumbnail(src.path, thumb)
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


def ocr_path(normalized_dir: Path, version_id: object) -> Path:
    return normalized_dir / str(version_id) / "ocr.json"


LOW_CONFIDENCE = 40.0


class OcrStep:
    """이미지와 텍스트가 없는 PDF 쪽만 OCR한다. 결과는 ocr.json에 저장하고 정규화 단계가 합친다.

    재시도 방법(작업 옵션 retry_method): enhance(밝기·대비 보정), layout(페이지 레이아웃 분석),
    skip(원문만 유지하고 OCR 건너뛰기)
    """

    version = "ocr:tesseract-best@1"

    def __init__(
        self, client: OcrClient, blobs: BlobStore, normalized_dir: Path, max_pages: int = 500
    ) -> None:
        self._client = client
        self._blobs = blobs
        self._normalized = normalized_dir
        self._max_pages = max_pages  # 한 문서에서 글자 인식할 최대 쪽 수(자원 고갈 방지, Phase 43)

    def __call__(self, ctx: StepContext) -> StepResult:
        job = ctx.job
        doc = load_extracted(self._normalized, job.version_id)
        if doc is None or not doc.needs_ocr_pages:
            return StepResult(Outcome.SKIP)
        method = str(ctx.options.get("retry_method") or "")
        if method == "skip":
            return StepResult(Outcome.SKIP)
        enhance = method == "enhance"
        psm = 3 if method == "layout" else 4
        assert job.blob_sha256
        path = self._blobs.path_of(job.blob_sha256)
        blocks: list[Block] = []
        confs: list[float] = []
        pages = list(doc.needs_ocr_pages)
        capped: tuple[str, ...] = ()
        if len(pages) > self._max_pages:
            capped = (f"글자가 없는 {len(pages)}쪽 중 앞 {self._max_pages}쪽만 글자 인식했습니다.",)
            pages = pages[: self._max_pages]
        try:
            if doc.metadata.get("image"):
                res = self._client.ocr(path.read_bytes(), enhance=enhance, psm=psm)
                confs.append(float(res.get("mean_conf") or 0))
                for r in res.get("regions", []):
                    blocks.append(
                        Block(
                            "ocr_region",
                            r["text"],
                            {"type": "image_ocr", "bbox": r["bbox"]},
                            {"conf": r["conf"]},
                        )
                    )
            else:
                for page in pages:
                    png = render_pdf_png(path, page, ctx.options.get("password"))
                    res = self._client.ocr(png, enhance=enhance, psm=psm)
                    if res.get("regions"):
                        confs.append(float(res.get("mean_conf") or 0))
                    for r in res.get("regions", []):
                        blocks.append(
                            Block(
                                "ocr_region",
                                r["text"],
                                {"type": "pdf_page", "page": page, "bbox": r["bbox"], "ocr": True},
                                {"conf": r["conf"]},
                            )
                        )
        except OcrUnavailable as exc:
            raise StepError(
                "OCR_FAILED", "이미지 글자를 읽는 서비스에 연결하지 못했습니다.", retryable=True
            ) from exc
        mean = round(sum(confs) / len(confs), 1) if confs else 0.0
        warnings: tuple[str, ...] = capped
        if blocks and mean < LOW_CONFIDENCE:
            warnings += ("글자 인식 신뢰도가 낮습니다. 밝기·대비 보정 후 다시 시도할 수 있습니다.",)
        out = ocr_path(self._normalized, job.version_id)
        save_doc(
            out, NormalizedDocument(blocks=tuple(blocks), metadata={"mean_conf": mean}, warnings=warnings)
        )
        return StepResult(
            Outcome.PARTIAL if warnings else Outcome.OK,
            {"path": str(out), "regions": len(blocks), "mean_conf": mean, "method": method or "default"},
            warnings=warnings,
        )


def render_pdf_png(path: Path, page: int, password: object = None) -> bytes:
    import io

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path), password=str(password) if password else None)
    try:
        pg = doc[page - 1]
        scale = 1700 / max(pg.get_width(), 1)
        buf = io.BytesIO()
        pg.render(scale=scale).to_pil().convert("L").save(buf, "PNG")
        pg.close()
        return buf.getvalue()
    finally:
        doc.close()


class ContentStore(Protocol):
    def replace_blocks(
        self,
        item_id: UUID,
        version_id: UUID,
        processor_version: str,
        blocks: list[Block],
        summary: str,
        sensitive: bool,
        now: datetime,
        title: str | None = None,
    ) -> list[UUID]: ...


def merge_documents(extracted: NormalizedDocument | None, ocr: NormalizedDocument | None) -> list[Block]:
    """추출 블록과 OCR 블록을 원문 순서(PDF는 쪽 순서)로 합친다."""
    base = list(extracted.blocks) if extracted else []
    extra = list(ocr.blocks) if ocr else []
    if not extra:
        return base
    if not base:
        return extra

    def page(b: Block) -> int:
        return int(b.location.get("page") or 0)

    if any("page" in b.location for b in base + extra):
        return sorted(base + extra, key=page)  # 같은 쪽 안에서는 기존 순서 유지 (안정 정렬)
    return base + extra


class NormalizeStep:
    """블록 저장, 로컬 요약, 민감정보 판정. 일부 실패(경고)가 있으면 부분 성공."""

    version = "normalize@1"

    def __init__(self, content: ContentStore, normalized_dir: Path, clock: Callable[[], datetime]) -> None:
        self._content = content
        self._normalized = normalized_dir
        self._clock = clock

    def __call__(self, ctx: StepContext) -> StepResult:
        job = ctx.job
        extracted = load_extracted(self._normalized, job.version_id)
        ocr_file = ocr_path(self._normalized, job.version_id)
        ocr = NormalizedDocument.from_json(ocr_file.read_text("utf-8")) if ocr_file.is_file() else None
        blocks = [b for b in merge_documents(extracted, ocr) if b.text.strip()]
        full = "\n".join(b.text for b in blocks)
        summary = local_summary(full)
        if not summary:
            meta = extracted.metadata if extracted else {}
            kind = (
                "image"
                if meta.get("image")
                else "unsupported"
                if meta.get("unsupported")
                else ("url" if job.item_kind == "url" else "default")
            )
            summary = EMPTY_SUMMARY[kind]
        sensitive = is_sensitive(full)
        # URL은 저장 시 도메인을 제목으로 쓰다가 페이지 제목을 알게 되면 바꾼다 (사용자 제목이 있으면 그것이 우선)
        title = (extracted.title_hint or None) if extracted and job.item_kind == "url" else None
        self._content.replace_blocks(
            job.item_id, job.version_id, self.version, blocks, summary, sensitive, self._clock(), title=title
        )
        warnings = tuple((extracted.warnings if extracted else ()) + (ocr.warnings if ocr else ()))
        return StepResult(
            Outcome.PARTIAL if warnings and blocks else Outcome.OK,
            {"blocks": len(blocks), "chars": len(full), "sensitive": sensitive},
            warnings=warnings,
        )


class BlockSource(Protocol):
    def load_blocks(self, version_id: UUID) -> list[tuple[UUID, Block]]: ...


class SearchIndexStore(Protocol):
    def replace_chunks(self, item_id: UUID, version_id: UUID, chunks: list[Chunk], now: datetime) -> int: ...


class IndexTextStep:
    """청크 분할 → 키워드 색인(tsvector) + 자료 메타데이터 검색 필드 (구현설계서 10.4·11.2).

    이 단계가 끝나면 키워드·파일명 검색이 된다. 본문이 없는 자료(미지원 형식 등)도 파일명·경로로 검색된다.
    """

    version = "index_text@1"

    def __init__(self, blocks: BlockSource, index: SearchIndexStore, clock: Callable[[], datetime]) -> None:
        self._blocks = blocks
        self._index = index
        self._clock = clock

    def __call__(self, ctx: StepContext) -> StepResult:
        job = ctx.job
        chunks = chunk_blocks(self._blocks.load_blocks(job.version_id))
        count = self._index.replace_chunks(job.item_id, job.version_id, chunks, self._clock())
        return StepResult(Outcome.OK, {"chunks": count, "chars": sum(len(c.text) for c in chunks)})


class EmbeddingStore(Protocol):
    def pending_chunks(self, version_id: UUID, model_version: str) -> list[tuple[UUID, str]]: ...

    def save(self, model_version: str, pairs: list[tuple[UUID, list[float]]]) -> None: ...


EMBED_DIM = 768


class EmbedStep:
    """현재 청크를 배치(기본 32)로 임베딩해 chunk_embeddings에 model_version과 함께 저장한다.

    서비스·모델이 없으면 EMBED_UNAVAILABLE(재시도 가능, 지수 백오프). 키워드 색인은 앞 단계에서 이미 끝나
    있으므로 임베딩이 실패해도 키워드·파일명 검색은 계속 된다.
    """

    version = "embed@1"

    def __init__(self, provider: EmbeddingProvider, store: EmbeddingStore, batch: int = 32) -> None:
        self._provider = provider
        self._store = store
        self._batch = batch

    def __call__(self, ctx: StepContext) -> StepResult:
        try:
            model = self._provider.model_version()
        except EmbeddingModelMissing:
            # 모델 미설치: 의미 검색 없이 끝낸다. 키워드·파일명 검색은 그대로 된다
            return StepResult(Outcome.SKIP, warnings=("의미 검색 모델이 설치되지 않았습니다.",))
        except EmbeddingUnavailable as exc:
            raise StepError(
                "EMBED_UNAVAILABLE",
                "의미 검색 준비에 실패했습니다. 키워드 검색은 사용할 수 있습니다.",
                retryable=True,
            ) from exc
        try:
            pending = self._store.pending_chunks(ctx.job.version_id, model)
            done = 0
            for i in range(0, len(pending), self._batch):
                part = pending[i : i + self._batch]
                result = self._provider.embed([t for _, t in part], "passage")
                if result.dim != EMBED_DIM or result.model_version != model:
                    raise EmbeddingUnavailable(
                        f"모델이 바뀌었습니다: {result.model_version} ({result.dim}차원)"
                    )
                self._store.save(model, [(cid, v) for (cid, _), v in zip(part, result.vectors, strict=True)])
                done += len(part)
        except EmbeddingUnavailable as exc:
            raise StepError(
                "EMBED_UNAVAILABLE",
                "의미 검색 준비에 실패했습니다. 키워드 검색은 사용할 수 있습니다.",
                retryable=True,
            ) from exc
        if not pending:
            return StepResult(Outcome.SKIP)
        rebuild = getattr(self._store, "rebuild_relations", None)
        if rebuild is not None:
            try:  # 비슷한 자료 관계(Phase 33). 실패해도 임베딩 결과는 유지한다
                rebuild(ctx.job.item_id)
            except Exception:
                _rel_log.warning("관계 재생성 실패", exc_info=True)
        return StepResult(Outcome.OK, {"embedded": done, "model_version": model})


class UrlExtractStep:
    """사용자가 저장한 URL을 SSRF 검사를 거쳐 가져와 본문·메타데이터를 추출한다 (구현설계서 7.7).

    가져온 원문(HTML 등)은 스냅샷으로 원본 저장소에 보관하고, 사용자가 입력한 URL 원본은 그대로 둔다.
    """

    version = "url@1"

    def __init__(
        self,
        blobs: BlobStore,
        normalized_dir: Path,
        fetcher: Callable[[str], FetchResult] = fetch,
        yt_info: Callable[[str], dict[str, Any]] = youtube_info,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._blobs = blobs
        self._normalized = normalized_dir
        self._fetch = fetcher
        self._yt_info = yt_info
        self._clock = clock

    def __call__(self, ctx: StepContext) -> StepResult:
        job = ctx.job
        if not job.blob_sha256 or not self._blobs.exists(job.blob_sha256):
            raise StepError("EXTRACT_CORRUPTED", "저장한 URL을 찾을 수 없습니다.", retryable=False)
        url = self._blobs.path_of(job.blob_sha256).read_text("utf-8").strip()
        snapshot: str | None = None
        try:
            if youtube_id(url):
                try:
                    info = self._yt_info(url)
                except Exception as exc:
                    msg = str(exc).lower()
                    if any(w in msg for w in ("unavailable", "private", "removed", "deleted", "not exist")):
                        raise StepError(
                            "URL_FETCH_FAILED",
                            "삭제되었거나 비공개인 영상입니다. 주소만 보관합니다.",
                            retryable=False,
                        ) from exc
                    raise FetchFailed(str(exc)) from exc
                doc = youtube_document(url, info, lambda u: self._fetch(u).body, self._clock())
            else:
                res = self._fetch(url)
                snapshot = self._blobs.put([res.body]).sha256
                doc = self._document(res)
        except UrlBlocked as exc:
            raise StepError("URL_BLOCKED_PRIVATE", "이 주소는 수집할 수 없습니다.", retryable=False) from exc
        except FetchFailed as exc:
            raise StepError("URL_FETCH_FAILED", "페이지를 가져오지 못했습니다.", retryable=True) from exc
        if snapshot:
            doc = NormalizedDocument(
                blocks=doc.blocks,
                title_hint=doc.title_hint,
                metadata={**doc.metadata, "snapshot_sha256": snapshot},
                needs_ocr_pages=doc.needs_ocr_pages,
                warnings=doc.warnings,
            )
        out = extract_path(self._normalized, job.version_id)
        save_doc(out, doc)
        body_blocks = [b for b in doc.blocks if b.block_type != "metadata"]
        outcome = Outcome.PARTIAL if doc.warnings and doc.blocks else Outcome.OK
        return StepResult(
            outcome,
            {
                "path": str(out),
                "blocks": len(doc.blocks),
                "body_blocks": len(body_blocks),
                "snapshot": snapshot,
            },
            warnings=doc.warnings,
        )

    def _document(self, res: FetchResult) -> NormalizedDocument:
        ctype = res.content_type
        if ctype in ("text/html", "application/xhtml+xml") or (not ctype and res.body.lstrip()[:1] == b"<"):
            return html_document(res.body, res.url, res.fetched_at)
        if ctype.startswith("text/"):
            text = res.body.decode("utf-8", errors="replace")
            paras = [p.strip() for p in text.split("\n\n") if p.strip()]
            return NormalizedDocument(
                blocks=tuple(
                    Block("paragraph", p, {"type": "web_paragraph", "index": i + 1})
                    for i, p in enumerate(paras)
                )
            )
        if ctype == "application/pdf":
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "page.pdf"
                p.write_bytes(res.body)
                return PdfExtractor().extract(Source(path=p, mime=ctype, ext="PDF", filename="page.pdf"))
        return NormalizedDocument(blocks=(), warnings=("HTML·텍스트·PDF가 아니어서 원본만 저장했습니다.",))


class ExtractRouter:
    """자료 종류에 따라 파일 추출기와 URL 수집기를 고른다."""

    def __init__(self, files: ExtractStep, urls: UrlExtractStep) -> None:
        self._files = files
        self._urls = urls
        self.version = f"{files.version}|{urls.version}"

    def __call__(self, ctx: StepContext) -> StepResult:
        return self._urls(ctx) if ctx.job.item_kind == "url" else self._files(ctx)
