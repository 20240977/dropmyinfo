"""정규화·로컬 요약·민감정보·비밀번호 전달 (Phase 14, FR-EXT-008·010, FR-AI-010)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from dropmyinfo.adapters.inbound.http.secrets import JobSecrets, token_ok
from dropmyinfo.adapters.inbound.worker.steps import NormalizeStep, merge_documents, ocr_path, save_doc
from dropmyinfo.application.ports.pipeline import JobInfo, Outcome, StepContext
from dropmyinfo.bootstrap.settings import Settings
from dropmyinfo.bootstrap.step_handlers import build_handlers
from dropmyinfo.domain.document import Block, NormalizedDocument
from dropmyinfo.domain.sensitivity import is_sensitive, scan
from dropmyinfo.domain.summary import local_summary

NOW = datetime(2026, 11, 26, tzinfo=UTC)


class MemoryContent:
    def __init__(self) -> None:
        self.saved: dict[str, Any] = {}

    def replace_blocks(self, item_id: UUID, version_id: UUID, pv: str, blocks: list[Block], summary: str,
                       sensitive: bool, now: datetime, title: str | None = None) -> list[UUID]:  # fmt: skip
        self.saved = {"blocks": blocks, "summary": summary, "sensitive": sensitive, "title": title}
        return [uuid4() for _ in blocks]


def job(kind: str = "file") -> JobInfo:
    return JobInfo(
        id=uuid4(), item_id=uuid4(), version_id=uuid4(), kind="ingest", state="running", current_step="normalize",
        attempt_count=1, options={}, processing_state="NORMALIZING", ai_state="AI_NOT_REQUESTED", item_kind=kind,
        ext="PDF", mime="application/pdf", blob_sha256="a" * 64, original_name="a.pdf",
    )  # fmt: skip


def test_local_summary_matches_prototype_rule() -> None:
    assert local_summary("# 제목\n\n- 항목 **강조**\n```py\ncode\n```\n끝") == "제목 항목 강조 끝"
    assert local_summary("가" * 200).endswith("…") and len(local_summary("가" * 200)) == 151
    assert local_summary("   ") == ""


def test_merge_orders_ocr_pages_into_pdf() -> None:
    ext = NormalizedDocument((Block("paragraph", "1쪽", {"type": "pdf_page", "page": 1}),
                              Block("paragraph", "3쪽", {"type": "pdf_page", "page": 3})))  # fmt: skip
    ocr = NormalizedDocument((Block("ocr_region", "2쪽 OCR", {"type": "pdf_page", "page": 2}),))
    assert [b.text for b in merge_documents(ext, ocr)] == ["1쪽", "2쪽 OCR", "3쪽"]
    assert [b.text for b in merge_documents(NormalizedDocument(()), ocr)] == ["2쪽 OCR"]


def test_normalize_saves_blocks_summary_and_partial(tmp_path: Path) -> None:
    j = job()
    norm = tmp_path / "normalized"
    save_doc(norm / str(j.version_id) / "extract.json",
             NormalizedDocument((Block("paragraph", "네트워크 프로그래밍 과제", {"type": "pdf_page", "page": 1}),),
                                warnings=("2쪽을 읽지 못했습니다.",)))  # fmt: skip
    save_doc(ocr_path(norm, j.version_id), NormalizedDocument(()))
    content = MemoryContent()
    res = NormalizeStep(content, norm, lambda: NOW)(StepContext(j, "normalize", {}))
    assert res.outcome is Outcome.PARTIAL
    assert content.saved["summary"] == "네트워크 프로그래밍 과제"
    assert content.saved["sensitive"] is False


def test_normalize_empty_image_gets_friendly_summary(tmp_path: Path) -> None:
    j = job()
    norm = tmp_path / "normalized"
    save_doc(norm / str(j.version_id) / "extract.json", NormalizedDocument((), metadata={"image": True}))
    content = MemoryContent()
    NormalizeStep(content, norm, lambda: NOW)(StepContext(j, "normalize", {}))
    assert content.saved["summary"].startswith("이미지에서 읽을 수 있는 글자를 찾지 못했습니다")


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("주민등록번호 900101-1234568", "주민등록번호"),  # 체크섬 유효
        ("카드 4111 1111 1111 1111", "카드번호"),  # Luhn 유효
        ("여권 M12345678 발급", "여권번호"),
        ("입금 계좌: 110-123-456789", "계좌번호"),
        ("010-1234-5678, 010-2222-3333, 01099998888", "휴대전화번호"),
    ],
)
def test_sensitive_patterns(text: str, kind: str) -> None:
    assert kind in [f.kind for f in scan(text)]


@pytest.mark.parametrize(
    "text",
    [
        "주문번호 900101-1234567 확인",  # 체크섬 틀림 → 주민번호 아님
        "1111 1111 1111 1111",  # 같은 숫자 반복
        "문의: 010-1234-5678",  # 연락처 하나
        "과제 마감 2026-12-03, 학번 20231234",
    ],
)
def test_not_sensitive(text: str) -> None:
    assert not is_sensitive(text)


def test_job_secrets_are_single_use() -> None:
    s = JobSecrets()
    jid = uuid4()
    s.put(jid, "pw")
    assert s.take(jid) == "pw"
    assert s.take(jid) is None
    assert token_ok("abc", "abc") and not token_ok("abc", "abd") and not token_ok("", "")


def test_all_pipeline_handlers_are_registered(tmp_path: Path) -> None:
    from sqlalchemy import create_engine

    handlers = build_handlers(
        Settings(data_dir=tmp_path, database_url="sqlite://"), create_engine("sqlite://")
    )
    assert {"extract", "ocr", "normalize", "index_text"} <= set(handlers)
