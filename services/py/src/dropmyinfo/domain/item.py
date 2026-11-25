"""자료(Item)와 버전 도메인 규칙."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from dropmyinfo.domain.states import AiState, ProcessingState, settle_searchable, transition


class ItemKind(StrEnum):
    FILE = "file"
    MARKDOWN = "markdown"
    NOTE = "note"
    URL = "url"


class FormatCluster(StrEnum):
    DOCUMENTS = "documents"
    SHEETS = "sheets"
    IMAGES = "images"
    NOTES = "notes"
    OTHER = "other"


# 프로토타입 clusterFor()와 같은 규칙
_CLUSTER_BY_EXT: dict[str, FormatCluster] = {
    **dict.fromkeys(("XLS", "XLSX", "CSV"), FormatCluster.SHEETS),
    **dict.fromkeys(("JPG", "JPEG", "PNG", "WEBP", "GIF"), FormatCluster.IMAGES),
    **dict.fromkeys(("MD", "TXT", "NOTE"), FormatCluster.NOTES),
    **dict.fromkeys(("PDF", "DOC", "DOCX", "PPT", "PPTX"), FormatCluster.DOCUMENTS),
}

CLUSTER_TITLES: dict[FormatCluster, str] = {
    FormatCluster.DOCUMENTS: "문서",
    FormatCluster.SHEETS: "표·스프레드시트",
    FormatCluster.IMAGES: "이미지",
    FormatCluster.NOTES: "텍스트·메모",
    FormatCluster.OTHER: "기타",
}
CLUSTER_COLORS: dict[FormatCluster, str] = {
    FormatCluster.DOCUMENTS: "#6f86ff",
    FormatCluster.SHEETS: "#20a77c",
    FormatCluster.IMAGES: "#ef8c3c",
    FormatCluster.NOTES: "#aa5fd6",
    FormatCluster.OTHER: "#536581",
}


def ext_of(filename: str) -> str:
    """'report.final.PDF' → 'PDF'. 확장자가 없으면 'FILE' (프로토타입과 같음)."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stripped = name.lstrip(".")
    if "." not in stripped or name.endswith("."):
        return "FILE"
    return stripped.rsplit(".", 1)[-1].upper()


def cluster_for(ext: str) -> FormatCluster:
    return _CLUSTER_BY_EXT.get(ext.upper(), FormatCluster.OTHER)


def kind_for_ext(ext: str) -> ItemKind:
    return ItemKind.MARKDOWN if ext.upper() == "MD" else ItemKind.FILE


def title_from_filename(filename: str) -> str:
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.[^.]+$", "", name)
    return stem or name or "이름 없는 파일"


def title_from_text(body: str, limit: int = 54) -> str:
    """메모 제목: 첫 번째 비어 있지 않은 줄, Markdown 제목 기호 제거 (프로토타입·PRD UI-4.2)."""
    for line in body.splitlines():
        cleaned = re.sub(r"^#+\s*", "", line).strip()
        if cleaned:
            return cleaned[:limit]
    return "새 메모"


@dataclass(frozen=True)
class Item:
    id: UUID
    item_kind: ItemKind
    ext: str
    system_title: str
    processing_state: ProcessingState
    ai_state: AiState
    saved_at: datetime
    updated_at: datetime
    ai_title: str | None = None
    user_title: str | None = None
    current_version_id: UUID | None = None
    local_summary: str | None = None
    tags: tuple[str, ...] = field(default_factory=tuple)

    @property
    def format_cluster(self) -> FormatCluster:
        return cluster_for(self.ext)

    @property
    def display_title(self) -> str:
        return self.user_title or self.ai_title or self.system_title

    @property
    def editable(self) -> bool:
        """원문 편집은 직접 작성 메모와 Markdown만 허용 (FR-EDT-005)."""
        return self.item_kind in (ItemKind.NOTE, ItemKind.MARKDOWN)

    def move_to(self, target: ProcessingState, now: datetime) -> Item:
        return replace(self, processing_state=transition(self.processing_state, target), updated_at=now)

    def finish_indexing(self, now: datetime) -> Item:
        return self.move_to(settle_searchable(self.ai_state), now)

    def with_ai_title(self, title: str, now: datetime) -> Item:
        """AI 제목은 저장하되 사용자 확정 제목을 덮어쓰지 않는다 (FR-AI-006)."""
        return replace(self, ai_title=title, updated_at=now)
