"""자료 상세 뷰어 규칙 (구현설계서 15.2, PRD UI-5.7, NFR-SEC-008).

- 형식마다 어떤 뷰어로 보여 줄지 정한다.
- 원본을 브라우저 안에서 바로 열어도 되는 형식은 PDF·래스터 이미지·일반 텍스트뿐이다.
  HTML·SVG·Office 문서처럼 스크립트나 외부 참조를 품을 수 있는 형식은 항상 내려받기(attachment)로만 준다.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import quote

from dropmyinfo.domain.filenames import last_segment, strip_invisible_name


class ViewerKind(StrEnum):
    PDF = "pdf"
    IMAGE = "image"
    DOCX = "docx"
    SHEET = "sheet"
    SLIDES = "slides"
    TEXT = "text"
    WEB = "web"
    UNSUPPORTED = "unsupported"


_VIEWER_BY_EXT: dict[str, ViewerKind] = {
    "PDF": ViewerKind.PDF,
    **dict.fromkeys(("JPG", "JPEG", "PNG", "WEBP", "GIF"), ViewerKind.IMAGE),
    **dict.fromkeys(("DOCX", "DOC", "HWP", "HWPX", "ODT", "RTF"), ViewerKind.DOCX),
    **dict.fromkeys(("XLSX", "XLS", "CSV", "TSV", "ODS"), ViewerKind.SHEET),
    **dict.fromkeys(("PPTX", "PPT", "ODP"), ViewerKind.SLIDES),
    **dict.fromkeys(("TXT", "MD", "NOTE", "LOG", "JSON", "XML", "YAML", "YML"), ViewerKind.TEXT),
}

# 브라우저에서 바로 열어도 안전한 형식만 (확장자 → Content-Type)
_INLINE_TYPES: dict[str, str] = {
    "PDF": "application/pdf",
    "PNG": "image/png",
    "JPG": "image/jpeg",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
    "TXT": "text/plain; charset=utf-8",
    "MD": "text/plain; charset=utf-8",
    "NOTE": "text/plain; charset=utf-8",
    "URL": "text/plain; charset=utf-8",
}


def viewer_kind(ext: str, item_kind: str) -> ViewerKind:
    if item_kind == "url":
        return ViewerKind.WEB
    if item_kind in ("note", "markdown"):
        return ViewerKind.TEXT
    return _VIEWER_BY_EXT.get(ext.upper(), ViewerKind.UNSUPPORTED)


@dataclass(frozen=True)
class OriginalDelivery:
    media_type: str
    inline: bool
    content_disposition: str


def _ascii_fallback(name: str) -> str:
    safe = "".join(c if 32 <= ord(c) < 127 and c not in '"\\;' else "_" for c in name)
    return safe.strip() or "download"


def original_delivery(ext: str, filename: str, download: bool) -> OriginalDelivery:
    """원본 응답 형식. 한글 파일명은 RFC 5987(filename*)로 넘긴다."""
    media = _INLINE_TYPES.get(ext.upper())
    inline = media is not None and not download
    name = last_segment(strip_invisible_name(filename)) or "download"
    disposition = (
        f'{"inline" if inline else "attachment"}; filename="{_ascii_fallback(name)}"; '
        f"filename*=UTF-8''{quote(name, safe='')}"
    )
    return OriginalDelivery(
        media_type=media if inline and media else "application/octet-stream",
        inline=inline,
        content_disposition=disposition,
    )
