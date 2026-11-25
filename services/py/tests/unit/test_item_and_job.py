from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from dropmyinfo.domain.item import (
    FormatCluster,
    Item,
    ItemKind,
    cluster_for,
    ext_of,
    kind_for_ext,
    title_from_filename,
    title_from_text,
)
from dropmyinfo.domain.job import (
    ErrorCode,
    JobState,
    auto_retry_allowed,
    backoff_seconds,
    can_job_transition,
    steps_from,
)
from dropmyinfo.domain.states import AiState
from dropmyinfo.domain.states import ProcessingState as P

NOW = datetime(2026, 11, 25, tzinfo=UTC)


@pytest.mark.parametrize(
    ("name", "ext"),
    [
        ("a.pdf", "PDF"),
        ("report.final.Docx", "DOCX"),
        ("README", "FILE"),
        (".bashrc", "FILE"),
        ("x.", "FILE"),
        ("폴더/사진.JPEG", "JPEG"),
    ],
)
def test_ext_of(name: str, ext: str) -> None:
    assert ext_of(name) == ext


@pytest.mark.parametrize(
    ("ext", "cluster"),
    [
        ("PDF", FormatCluster.DOCUMENTS),
        ("pptx", FormatCluster.DOCUMENTS),
        ("CSV", FormatCluster.SHEETS),
        ("WEBP", FormatCluster.IMAGES),
        ("MD", FormatCluster.NOTES),
        ("NOTE", FormatCluster.NOTES),
        ("URL", FormatCluster.OTHER),
        ("ZIP", FormatCluster.OTHER),
    ],
)
def test_cluster_matches_prototype(ext: str, cluster: FormatCluster) -> None:
    assert cluster_for(ext) is cluster


def test_kind_and_titles() -> None:
    assert kind_for_ext("md") is ItemKind.MARKDOWN
    assert title_from_filename("과제/week12/안내문.pdf") == "안내문"
    assert title_from_text("\n\n## 팀 프로젝트 아이디어\n본문") == "팀 프로젝트 아이디어"
    assert title_from_text("   \n") == "새 메모"


def _item(**kw: Any) -> Item:
    base: dict[str, Any] = {
        "id": uuid4(),
        "item_kind": ItemKind.NOTE,
        "ext": "NOTE",
        "system_title": "시스템",
        "processing_state": P.EMBEDDING,
        "ai_state": AiState.NOT_REQUESTED,
        "saved_at": NOW,
        "updated_at": NOW,
    }
    base.update(kw)
    return Item(**base)


def test_user_title_wins_over_ai_title() -> None:
    item = _item(user_title="내 제목").with_ai_title("AI 제목", NOW)
    assert item.display_title == "내 제목"
    assert item.ai_title == "AI 제목"


def test_finish_indexing_respects_ai_axis() -> None:
    assert _item().move_to(P.SEARCHABLE, NOW).finish_indexing(NOW).processing_state is P.READY
    pending = _item(ai_state=AiState.PENDING).move_to(P.SEARCHABLE, NOW)
    assert pending.processing_state is P.SEARCHABLE


def test_only_notes_and_markdown_editable() -> None:
    assert _item().editable
    assert _item(item_kind=ItemKind.MARKDOWN).editable
    assert not _item(item_kind=ItemKind.FILE, ext="PDF").editable


def test_job_transitions() -> None:
    assert can_job_transition(JobState.FAILED, JobState.QUEUED)
    assert not can_job_transition(JobState.SUCCEEDED, JobState.QUEUED)
    assert can_job_transition(JobState.RUNNING, JobState.CANCELLED)


def test_steps_from_failed_step() -> None:
    assert steps_from("ocr") == ("ocr", "normalize", "index_text", "embed")
    with pytest.raises(ValueError, match="알 수 없는"):
        steps_from("nope")


def test_retry_policy() -> None:
    assert auto_retry_allowed(ErrorCode.OCR_FAILED, 0)
    assert not auto_retry_allowed(ErrorCode.OCR_FAILED, 1)
    assert not auto_retry_allowed(ErrorCode.EXTRACT_CORRUPTED, 0)
    assert [backoff_seconds(a) for a in range(6)] == [60, 120, 240, 480, 960, 960]
