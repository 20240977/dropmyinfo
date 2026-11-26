"""파서 판 변경 시 선택 재처리 (Phase 39, FR-EXT-009)."""

from __future__ import annotations

from dropmyinfo.adapters.inbound.http.routes.processing import is_stale, parse_extract_version

REC = "extract:markdown@1.0.0,pdf@1.0.0,docx@1.0.0,text@1.0.0|url@1"


def test_parse() -> None:
    assert parse_extract_version(REC) == {
        "markdown": "1.0.0",
        "pdf": "1.0.0",
        "docx": "1.0.0",
        "text": "1.0.0",
    }


def test_only_changed_versions_are_stale() -> None:
    same = {"markdown": "1.0.0", "pdf": "1.0.0", "docx": "1.0.0", "text": "1.0.0", "xlsx": "1.0.0"}
    assert not is_stale(REC, same)  # 새로 생긴 추출기(xlsx)만으로는 다시 하지 않는다
    assert is_stale(REC, {**same, "pdf": "1.1.0"})  # pdf 파서가 바뀌면 다시 추출
