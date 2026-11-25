"""민감정보 탐지 (구현설계서 10.5, FR-AI-010).

민감 자료는 자동 AI 분석과 질문 근거 전송에서 빠지고, 사용자가 자료별로 허용해야 외부로 보낼 수 있다.
오탐을 줄이려고 체크섬이 있는 번호는 체크섬까지 확인한다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_RRN = re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})-?([1-8])(\d{6})(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_PHONE = re.compile(r"(?<!\d)01[016789][-. ]?\d{3,4}[-. ]?\d{4}(?!\d)")
_PASSPORT = re.compile(r"(?<![A-Z0-9])[MSROD]\d{8}(?![A-Z0-9])")
_ACCOUNT = re.compile(r"(?:계좌|입금|account)[^\n\d]{0,12}(\d{2,6}-\d{2,6}-\d{2,8})", re.IGNORECASE)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


@dataclass(frozen=True)
class Finding:
    kind: str
    count: int


def _rrn_valid(digits: str) -> bool:
    weights = (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5)
    total = sum(int(d) * w for d, w in zip(digits[:12], weights, strict=True))
    check = (11 - total % 11) % 10
    month, day = int(digits[2:4]), int(digits[4:6])
    return check == int(digits[12]) and 1 <= month <= 12 and 1 <= day <= 31


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def scan(text: str) -> list[Finding]:
    found: dict[str, int] = {}

    def add(kind: str, n: int = 1) -> None:
        found[kind] = found.get(kind, 0) + n

    for m in _RRN.finditer(text):
        if _rrn_valid("".join(m.groups())):
            add("주민등록번호")
    for m in _CARD.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and len(set(digits)) > 1 and _luhn(digits):
            add("카드번호")
    if n := len(_PASSPORT.findall(text)):
        add("여권번호", n)
    if n := len(_ACCOUNT.findall(text)):
        add("계좌번호", n)
    phones = len(_PHONE.findall(text))
    if phones >= 3:  # 연락처 한두 개는 흔하므로 여러 개일 때만
        add("휴대전화번호", phones)
    emails = len(set(_EMAIL.findall(text)))
    if emails >= 5:  # 명단 수준의 이메일 모음
        add("이메일 목록", emails)
    return [Finding(k, v) for k, v in found.items()]


def is_sensitive(text: str) -> bool:
    return bool(scan(text))
