"""로컬 요약 (구현설계서 D-IMP-14). 프로토타입 summarizeText와 같은 규칙: 기호를 지운 본문 앞 150자."""

from __future__ import annotations

import re

LIMIT = 150


def local_summary(text: str, limit: int = LIMIT) -> str:
    clean = re.sub(r"```[\s\S]*?```", " ", text)
    clean = re.sub(r"[#>*_`\-\[\]()|]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return ""
    return clean[:limit] + ("…" if len(clean) > limit else "")


EMPTY_SUMMARY = {
    "image": "이미지에서 읽을 수 있는 글자를 찾지 못했습니다. 파일명과 경로로 검색할 수 있습니다.",
    "unsupported": "이 형식은 원본과 파일 정보만 보관합니다. 파일명과 경로로 검색할 수 있습니다.",
    "url": "주소를 저장했습니다. 웹 본문은 수집이 끝나면 표시됩니다.",
    "default": "읽을 수 있는 본문이 없습니다. 파일명과 경로로 검색할 수 있습니다.",
}
