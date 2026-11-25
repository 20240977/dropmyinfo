"""실제 형식 판별 (NFR-SEC-006). 확장자보다 파일 내용(매직 바이트)을 우선한다."""

from __future__ import annotations

import mimetypes

import puremagic

# Office Open XML은 ZIP 컨테이너라 매직 바이트만으로는 application/zip으로 나온다. 확장자로 세분한다.
_OOXML = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
_TEXT_EXT = {
    "md": "text/markdown",
    "markdown": "text/markdown",
    "txt": "text/plain",
    "csv": "text/csv",
    "json": "application/json",
    "html": "text/html",
    "htm": "text/html",
}


def _looks_text(head: bytes) -> bool:
    if not head:
        return True
    if head.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        return True
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
        return True
    except UnicodeDecodeError as exc:
        # 잘린 다중 바이트 문자 때문이면 텍스트로 본다
        return exc.start >= len(head) - 3


class MagicFileTypeDetector:
    def detect(self, head: bytes, filename: str) -> str:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        mime = ""
        if head:
            try:
                matches = puremagic.magic_string(head, filename)
                if matches:
                    mime = matches[0].mime_type or ""
            except (puremagic.PureError, ValueError):
                mime = ""
        if mime in ("application/zip", "application/x-zip-compressed") and ext in _OOXML:
            return _OOXML[ext]
        if mime == "text/plain" and ext in _TEXT_EXT:
            return _TEXT_EXT[ext]
        if mime:
            return mime
        if _looks_text(head):
            return _TEXT_EXT.get(ext, "text/plain")
        guessed, _ = mimetypes.guess_type(filename)
        return guessed or "application/octet-stream"
