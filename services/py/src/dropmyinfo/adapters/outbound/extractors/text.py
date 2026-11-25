"""TXT·Markdown·직접 메모 추출기 (FR-EXT-011, FR-ING-011)."""

from __future__ import annotations

import re

from charset_normalizer import from_bytes
from markdown_it import MarkdownIt

from dropmyinfo.adapters.outbound.extractors.base import Source
from dropmyinfo.domain.document import Block, NormalizedDocument

TEXT_EXT = {
    "TXT",
    "LOG",
    "JSON",
    "XML",
    "YAML",
    "YML",
    "JS",
    "TS",
    "PY",
    "JAVA",
    "C",
    "CPP",
    "H",
    "CSS",
    "SQL",
    "INI",
}


def decode_text(raw: bytes) -> str:
    """UTF-8(BOM)·UTF-16·CP949 등을 자동 판별한다."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        best = from_bytes(raw).best()
        return str(best) if best else raw.decode("utf-8", errors="replace")


def _paragraphs(text: str) -> list[tuple[int, int, str]]:
    """빈 줄 기준 문단과 (시작 줄, 끝 줄) 위치."""
    out: list[tuple[int, int, str]] = []
    buf: list[str] = []
    start = 1
    for no, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            if not buf:
                start = no
            buf.append(line)
        elif buf:
            out.append((start, no - 1, "\n".join(buf)))
            buf = []
    if buf:
        out.append((start, start + len(buf) - 1, "\n".join(buf)))
    return out


class PlainTextExtractor:
    name = "text"
    version = "1.0.0"

    def can_handle(self, mime: str, ext: str) -> bool:
        if ext in ("MD", "MARKDOWN", "NOTE", "CSV", "HTML", "HTM"):
            return False
        return ext in TEXT_EXT or (
            mime.startswith("text/") and mime not in ("text/markdown", "text/csv", "text/html")
        )

    def extract(self, src: Source) -> NormalizedDocument:
        text = decode_text(src.path.read_bytes())
        blocks = tuple(
            Block("paragraph", para, {"type": "text_lines", "start": s, "end": e})
            for s, e, para in _paragraphs(text)
        )
        first = next((b.text.splitlines()[0].strip() for b in blocks), None)
        return NormalizedDocument(
            blocks=blocks, title_hint=first[:120] if first else None, metadata={"chars": len(text)}
        )


class MarkdownExtractor:
    """원문은 BLOB 그대로 두고, 제목·목록·코드·문단 구조를 블록으로 만든다."""

    name = "markdown"
    version = "1.0.0"

    def __init__(self) -> None:
        self._md = MarkdownIt("commonmark", {"html": False}).enable("table")

    def can_handle(self, mime: str, ext: str) -> bool:
        return ext in ("MD", "MARKDOWN", "NOTE") or mime == "text/markdown"

    def extract(self, src: Source) -> NormalizedDocument:
        text = decode_text(src.path.read_bytes())
        lines = text.splitlines()
        tokens = self._md.parse(text)
        blocks: list[Block] = []
        headings: list[tuple[int, str]] = []
        title: str | None = None
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok.map is None:
                i += 1
                continue
            start, end = tok.map[0] + 1, tok.map[1]
            raw = "\n".join(lines[tok.map[0] : tok.map[1]]).strip()
            loc = {"type": "text_lines", "start": start, "end": end}
            if tok.type == "heading_open":
                level = int(tok.tag[1])
                content = tokens[i + 1].content.strip()
                headings = [h for h in headings if h[0] < level] + [(level, content)]
                title = title or content
                blocks.append(Block("heading", content, loc, {"level": level}))
                i += 3
                continue
            path = [h[1] for h in headings]
            if tok.type in ("bullet_list_open", "ordered_list_open"):
                depth = 1
                j = i + 1
                while j < len(tokens) and depth:
                    if tokens[j].type in ("bullet_list_open", "ordered_list_open"):
                        depth += 1
                    elif tokens[j].type in ("bullet_list_close", "ordered_list_close"):
                        depth -= 1
                    j += 1
                items = [re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", ln) for ln in raw.splitlines()]
                blocks.append(Block("list", "\n".join(items), loc, {"heading_path": path}))
                i = j
                continue
            if tok.type in ("fence", "code_block"):
                blocks.append(
                    Block(
                        "code",
                        tok.content.rstrip("\n"),
                        loc,
                        {"lang": tok.info or None, "heading_path": path},
                    )
                )
            elif tok.type == "paragraph_open":
                blocks.append(Block("paragraph", tokens[i + 1].content, loc, {"heading_path": path}))
            elif tok.type == "table_open":
                blocks.append(Block("table", raw, loc, {"heading_path": path}))
            elif tok.type == "blockquote_open":
                blocks.append(
                    Block("paragraph", re.sub(r"^>\s?", "", raw, flags=re.M), loc, {"heading_path": path})
                )
            i += 1
            if tok.type in ("table_open", "blockquote_open"):
                close = tok.type.replace("_open", "_close")
                while i < len(tokens) and tokens[i].type != close:
                    i += 1
        if not title:
            first = next((ln.strip() for ln in lines if ln.strip()), None)
            title = re.sub(r"^#+\s*", "", first)[:120] if first else None
        return NormalizedDocument(
            blocks=tuple(blocks), title_hint=title, metadata={"chars": len(text), "markdown": True}
        )
