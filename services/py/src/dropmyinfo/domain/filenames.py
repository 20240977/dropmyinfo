"""파일 이름 정리 공통 규칙 (Phase 43, NFR-SEC-007).

사용자가 준 파일 이름은 화면 표시·응답 헤더·내보내기 ZIP·복사 폴더에 쓰인다. 어디서든 같은 규칙으로
보이지 않는 글자를 지운다. 오른쪽→왼쪽 덮어쓰기(U+202E)로 `보고서\u202efdp.exe`를 `보고서exe.pdf`처럼
보이게 하는 위장, 폭 없는 글자로 같은 이름을 다르게 만드는 일, 제어 문자로 헤더·로그를 깨는 일을 막는다.
"""

from __future__ import annotations

import re
import unicodedata

# C0·DEL·C1 제어 문자, 방향 제어(LRM·RLM·ALM·LRE~RLO·LRI~PDI), 폭 없는 글자·BOM
_INVISIBLE = re.compile(
    "[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]"
)
WINDOWS_FORBIDDEN = re.compile(r'[<>:"/\\|?*]')
WINDOWS_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\..*)?$", re.IGNORECASE)


def strip_invisible_name(name: str) -> str:
    """NFC로 맞추고 보이지 않는 글자(제어·방향 제어·폭 없는 글자)를 지운다."""
    return _INVISIBLE.sub("", unicodedata.normalize("NFC", name or ""))


def last_segment(name: str) -> str:
    """경로가 섞여 들어와도 마지막 부분만 쓴다(`../../x`, `C:\\a\\b`)."""
    return name.replace("\\", "/").rsplit("/", 1)[-1]


def windows_safe(name: str, fallback: str) -> str:
    """Windows에서 만들 수 있는 이름: 금지 문자는 `_`, 끝의 점·공백 제거, 예약 이름 앞에 `_`."""
    t = WINDOWS_FORBIDDEN.sub("_", strip_invisible_name(name)).strip(" .")
    if not t:
        return fallback
    if WINDOWS_RESERVED.match(t):
        t = f"_{t}"
    return t
