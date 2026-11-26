"""내보내기 형식 (Phase 37, 구현설계서 7.6, FR-EXP-001~003, NFR-COMP-005).

ZIP 하나에 상용 앱 없이 읽을 수 있는 표준 형식만 넣는다(UTF-8 이름·Markdown·JSON·평문 체크섬).

    README.txt                 이 내보내기를 읽는 방법
    metadata.json              자료 목록과 메타데이터(제목·경로·형식·크기·해시·태그·시각)
    originals/<이름>           내부에 보관한 원본 그대로
    normalized/<이름>.md       읽은 본문(Markdown)
    normalized/<이름>.json     읽은 본문 블록(위치 포함)
    notes/<이름>.md            사용자 메모
    manifest.sha256            위 모든 파일의 SHA-256 (sha256sum -c 형식)
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MANIFEST = "manifest.sha256"
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])$", re.IGNORECASE)

README = """DropMyInfo 내보내기

이 폴더는 DropMyInfo 없이도 읽을 수 있습니다.

- originals/   : 저장한 원본 파일 그대로입니다.
- normalized/  : DropMyInfo가 읽은 본문입니다. .md는 메모장·Markdown 편집기, .json은 아무 텍스트 편집기로 열 수 있습니다.
- notes/       : 자료에 붙인 내 메모입니다.
- metadata.json: 자료 목록(제목·원래 경로·형식·크기·해시·태그·저장 시각)입니다.
- manifest.sha256: 모든 파일의 SHA-256입니다. 리눅스·맥은 `sha256sum -c manifest.sha256`, Windows PowerShell은 Get-FileHash로 확인할 수 있습니다.

파일 이름은 UTF-8입니다. 같은 이름이 겹치지 않도록 이름 뒤에 자료 id 앞 8자리를 붙였습니다.
"""


def safe_base(title: str, item_id: str) -> str:
    """ZIP 안 파일 이름(확장자 제외): 금지 문자·예약 이름·경로 구분자를 없애고 자료 id 앞 8자리를 붙인다."""
    t = unicodedata.normalize("NFC", title or "").strip()
    t = _FORBIDDEN.sub("_", t).strip(" .")[:80] or "자료"
    if _RESERVED.match(t):
        t = f"_{t}"
    return f"{t}_{item_id[:8]}"


def original_name(title: str, item_id: str, original: str, ext: str) -> str:
    suffix = ""
    if "." in original.rsplit("/", 1)[-1]:
        suffix = "." + _FORBIDDEN.sub("_", original.rsplit(".", 1)[-1])[:16]
    elif ext and ext not in ("FILE", "NOTE", "URL"):
        suffix = "." + ext.lower()
    elif ext == "NOTE":
        suffix = ".md"
    return safe_base(title, item_id) + suffix


def blocks_to_markdown(title: str, blocks: list[dict[str, Any]]) -> str:
    """본문 블록 → Markdown. 위치가 바뀌는 곳(페이지·시트·슬라이드)에 소제목을 넣는다."""
    out = [f"# {title}", ""]
    last = None
    for b in blocks:
        loc = b.get("location") or {}
        label = _loc_label(loc)
        if label and label != last:
            out += [f"## {label}", ""]
            last = label
        text = (b.get("text") or "").rstrip()
        if text:
            out += [text, ""]
    return "\n".join(out).rstrip() + "\n"


def _loc_label(loc: dict[str, Any]) -> str:
    t = loc.get("type")
    if t == "pdf_page" and loc.get("page"):
        return f"{loc['page']}쪽"
    if t == "sheet_range" and loc.get("sheet"):
        return f"시트 {loc['sheet']}"
    if t == "slide" and loc.get("slide"):
        return f"슬라이드 {loc['slide']}"
    return ""


def manifest_text(entries: dict[str, str]) -> str:
    """{zip 안 경로: sha256} → sha256sum 형식(해시 두 칸 공백 경로), 경로 순."""
    return "".join(f"{h}  {p}\n" for p, h in sorted(entries.items()))


def parse_manifest(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if line.strip():
            h, p = line.split("  ", 1)
            out[p] = h
    return out
