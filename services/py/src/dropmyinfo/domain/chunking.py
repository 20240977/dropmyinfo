"""청크 분할 (구현설계서 10.4).

- 블록 경계를 넘지 않는 것이 기본. 짧은 블록은 같은 제목·같은 위치 묶음(같은 쪽·슬라이드·시트) 안에서 합친다.
- 목표 길이: 한국어 약 900자(영어 약 1,600자), 최대 1,500자(영어 2,700자).
- 최대를 넘는 블록만 문장 단위로 자르고 앞 조각과 15% 겹친다.
- 표(sheet_range·table): 다른 블록과 합치지 않고, 쪼갤 때는 헤더 행을 각 조각 앞에 반복하며 `[시트 범위]`를 앞에 붙인다.
- 모든 청크는 자기를 만든 블록 id를 가진다 → 원본 위치로 되돌아갈 수 있다.
- heading_path는 임베딩 입력 앞에만 붙이고 표시용 text에는 넣지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from dropmyinfo.domain.document import Block, location_label

OVERLAP = 0.15
_SENTENCE = re.compile(r"(?<=[.!?。…])\s+|(?<=다\.)\s*|\n+")
_HANGUL = re.compile(r"[가-힣]")
TABLE_TYPES = frozenset({"sheet_range", "table"})


def limits(text: str) -> tuple[int, int]:
    """(목표, 최대) 글자 수. 한글 비율이 30% 이상이면 한국어 기준."""
    letters = [c for c in text if c.isalpha()]
    korean = bool(letters) and sum(1 for c in letters if _HANGUL.match(c)) / len(letters) >= 0.3
    return (900, 1500) if korean else (1600, 2700)


@dataclass
class Chunk:
    block_ids: list[UUID]
    location: dict[str, Any]
    heading_path: str
    text: str
    ordinal: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def embedding_input(self, title: str) -> str:
        head = " > ".join(p for p in (title, self.heading_path) if p)
        return f"passage: {head}\n{self.text}" if head else f"passage: {self.text}"


def _heading_path(block: Block, current: str) -> str:
    path = block.location.get("heading_path")
    if isinstance(path, list) and path:
        return " > ".join(str(p) for p in path)
    return current


def _group_key(block: Block, heading: str) -> tuple[Any, ...]:
    loc = block.location
    t = loc.get("type")
    if t == "pdf_page":
        return ("pdf", loc.get("page"), heading)
    if t == "slide":
        return ("slide", loc.get("slide"), loc.get("part"))
    if t == "image_ocr":
        return ("image",)
    return (t, heading)


def _merge_location(first: dict[str, Any], last: dict[str, Any]) -> dict[str, Any]:
    loc = dict(first)
    if first.get("type") == "text_lines" and last.get("type") == "text_lines":
        loc["end"] = last.get("end", loc.get("end"))
    return loc


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE.split(text) if p and p.strip()]
    return parts or [text]


def _hard_split(piece: str, size: int) -> list[str]:
    return [piece[i : i + size] for i in range(0, len(piece), size)] or [piece]


def split_long(text: str, target: int, maximum: int) -> list[str]:
    """최대를 넘는 텍스트를 문장 단위로 목표 길이에 맞춰 자르고 15% 겹친다."""
    if len(text) <= maximum:
        return [text]
    sentences: list[str] = []
    for s in split_sentences(text):
        sentences.extend(_hard_split(s, maximum) if len(s) > maximum else [s])
    pieces: list[str] = []
    cur: list[str] = []
    size = 0
    for s in sentences:
        if cur and size + len(s) + 1 > target:
            pieces.append(" ".join(cur))
            # 겹침: 앞 조각 끝에서 목표의 15% 정도를 다음 조각 앞에 다시 넣는다
            keep: list[str] = []
            kept = 0
            for prev in reversed(cur):
                if kept + len(prev) > target * OVERLAP:
                    break
                keep.insert(0, prev)
                kept += len(prev) + 1
            cur, size = keep, kept
        cur.append(s)
        size += len(s) + 1
    if cur:
        pieces.append(" ".join(cur))
    # 겹침 때문에 최대를 넘으면 강제로 자른다
    out: list[str] = []
    for p in pieces:
        out.extend(_hard_split(p, maximum) if len(p) > maximum else [p])
    return out


def _table_chunks(bid: UUID, block: Block, heading: str, maximum: int) -> list[Chunk]:
    prefix = f"[{location_label(block.location)}] " if block.location.get("type") == "sheet_range" else ""
    lines = block.text.split("\n")
    header, rows = lines[0], lines[1:]
    if len(prefix) + len(block.text) <= maximum or not rows:
        return [Chunk([bid], dict(block.location), heading, prefix + block.text)]
    chunks: list[Chunk] = []
    cur: list[str] = []
    for row in rows:
        if cur and len(prefix) + len(header) + sum(len(r) + 1 for r in cur) + len(row) + 1 > maximum:
            chunks.append(Chunk([bid], dict(block.location), heading, prefix + "\n".join([header, *cur])))
            cur = []
        cur.append(row[: maximum - len(prefix) - len(header) - 2] if len(row) > maximum // 2 else row)
    if cur:
        chunks.append(Chunk([bid], dict(block.location), heading, prefix + "\n".join([header, *cur])))
    return chunks


def chunk_blocks(blocks: list[tuple[UUID, Block]]) -> list[Chunk]:
    whole = "".join(b.text for _, b in blocks[:200])
    target, maximum = limits(whole)
    chunks: list[Chunk] = []
    heading = ""
    pending: list[tuple[UUID, Block]] = []
    pending_key: tuple[Any, ...] | None = None
    pending_heading = ""

    def flush() -> None:
        nonlocal pending, pending_key
        if not pending:
            return
        text = "\n".join(b.text for _, b in pending)
        loc = _merge_location(pending[0][1].location, pending[-1][1].location)
        ids = [bid for bid, _ in pending]
        for piece in split_long(text, target, maximum):
            chunks.append(Chunk(ids, dict(loc), pending_heading, piece))
        pending, pending_key = [], None

    for bid, block in blocks:
        if not block.text.strip():
            continue
        if block.block_type == "heading":
            flush()
            heading = _heading_path(block, block.text.strip())
            # 제목 자체도 검색되도록 다음 본문 묶음의 첫 블록으로 둔다
            pending_heading = heading
            pending_key = _group_key(block, heading)
            pending = [(bid, block)]
            continue
        heading = _heading_path(block, heading)
        if block.block_type in TABLE_TYPES:
            flush()
            chunks.extend(_table_chunks(bid, block, heading, maximum))
            continue
        key = _group_key(block, heading)
        size = sum(len(b.text) + 1 for _, b in pending)
        if pending and (key != pending_key or size + len(block.text) > target):
            flush()
        if not pending:
            pending_key, pending_heading = key, heading
        pending.append((bid, block))
    flush()
    for i, c in enumerate(chunks):
        c.ordinal = i
    return chunks
