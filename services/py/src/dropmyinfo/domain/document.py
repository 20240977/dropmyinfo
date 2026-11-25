"""공통 내부 문서 모델 (구현설계서 10.2, FR-EXT-007).

모든 형식의 추출 결과는 이 모델로 바뀐 뒤 같은 청크·색인 파이프라인을 탄다.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

BLOCK_TYPES = frozenset(
    {
        "heading",
        "paragraph",
        "list",
        "code",
        "table",
        "page",
        "slide",
        "sheet_range",
        "ocr_region",
        "image",
        "metadata",
    }
)


@dataclass(frozen=True)
class Block:
    block_type: str
    text: str
    location: dict[str, Any]
    extra: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.block_type not in BLOCK_TYPES:
            raise ValueError(f"알 수 없는 블록 종류: {self.block_type}")


@dataclass(frozen=True)
class NormalizedDocument:
    blocks: tuple[Block, ...]
    title_hint: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    needs_ocr_pages: tuple[int, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def text_length(self) -> int:
        return sum(len(b.text) for b in self.blocks)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @staticmethod
    def from_json(raw: str) -> NormalizedDocument:
        d = json.loads(raw)
        return NormalizedDocument(
            blocks=tuple(Block(**b) for b in d["blocks"]),
            title_hint=d.get("title_hint"),
            metadata=d.get("metadata") or {},
            needs_ocr_pages=tuple(d.get("needs_ocr_pages") or ()),
            warnings=tuple(d.get("warnings") or ()),
        )


def location_label(loc: dict[str, Any]) -> str:
    """사용자에게 보이는 위치 문자열 (PRD UI-4.3): 'PDF 4쪽', 'Sheet1!B12:D18', '슬라이드 7', '이미지 OCR'."""
    t = loc.get("type")
    if t == "pdf_page":
        return f"PDF {loc.get('page')}쪽"
    if t == "sheet_range":
        return f"{loc.get('sheet')}!{loc.get('range')}"
    if t == "slide":
        return f"슬라이드 {loc.get('slide')}" + (" 발표자 메모" if loc.get("part") == "notes" else "")
    if t == "image_ocr":
        return "이미지 OCR"
    if t == "text_lines":
        start, end = loc.get("start"), loc.get("end")
        return f"{start}행" if start == end else f"{start}~{end}행"
    if t == "docx_block":
        path = loc.get("heading_path") or []
        return " > ".join(path) if path else f"문단 {loc.get('index')}"
    if t == "web_paragraph":
        return f"웹 문단 {loc.get('index')}"
    if t == "media_time":
        s = int(loc.get("start_s") or 0)
        return f"{s // 60}분 {s % 60}초"
    if t == "metadata":
        return {"filename": "파일명", "path": "경로", "title": "제목"}.get(
            str(loc.get("field")), "메타데이터"
        )
    return ""
