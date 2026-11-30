"""컴퓨터 비서 명령 분류 (Phase 34, 구현설계서 13.1, D-IMP-15, FR-AST-001·002·008).

규칙 기반이다. 판정 순서: 지원 안 함 → 오류 분석 → 상태 → 정리 복사 → 요약 → 검색.
`지원 안 함`이 정리 복사보다 먼저라서 "폴더로 옮겨줘"는 거부하고 복사 정리를 제안한다.
분류만 하고 아무것도 실행하지 않는다. 문장 속 셸 명령은 문자열로만 본다.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from dropmyinfo.domain.filenames import strip_invisible_name
from dropmyinfo.domain.search_text import compact

Intent = Literal["organize_copy", "summarize", "status", "analyze_error", "unsupported", "search"]
PLAN_TTL = timedelta(minutes=10)
MAX_TARGETS = 200

# 지원하지 않는 동작: 삭제·이동·실행·설치·권한 변경과 셸 명령 패턴
_UNSUPPORTED_WORDS = re.compile(
    r"삭제|지워|지우|없애|제거해|옮겨|옮기|이동(?:해|시켜|시키)|잘라\s*내|잘라내|붙여\s*넣어|실행(?:해|시켜|하고)|켜\s*줘|"
    r"설치|깔아|포맷|초기화해|종료해|재부팅|권한\s*(?:을|를)?\s*(?:바꿔|줘|변경)|비밀번호|암호를|업로드해|보내줘|전송해|"
    r"이름\s*(?:을|를)?\s*바꿔|이름\s*변경|덮어\s*써|덮어써"
)
_SHELL = re.compile(
    # 이름만 나와도 위험한 명령
    r"(?:^|[\s;&|`(])(?:rm|del|erase|rmdir|rd|mv|xcopy|robocopy|format|shutdown|curl|wget|chmod|chown|sudo|"
    r"taskkill|cmd|powershell|pwsh|iex|invoke-expression|remove-item|move-item|copy-item|rename-item|"
    r"set-executionpolicy|invoke-webrequest|start-process)(?:\s|$|\.exe|/)|"
    # 인터프리터는 옵션·스크립트 파일과 함께일 때만 (주제 이름 'python 과제'는 허용)
    r"(?:^|[\s;&|`(])(?:python3?|py|node|bash|sh|perl|ruby)\s+(?:-\w|\S+\.(?:py|js|sh|pl|rb)\b)|"
    r"\breg\s+(?:add|delete|import)\b|\bstart\s+(?:/|\S+\.exe)|\bsc\s+(?:delete|stop|config)\b|"
    r"-encodedcommand|\$\(|`[^`]+`|&&|\|\||;\s*\w+\s+-|\|\s*(?:sh|bash|iex)\b",
    re.IGNORECASE,
)
_STATUS = re.compile(
    r"pc\s*상태|컴퓨터\s*상태|메모리|램\b|ram\b|cpu|씨피유|용량|디스크|저장\s*공간|남은\s*공간|느려",
    re.IGNORECASE,
)
_ERROR = re.compile(r"오류|에러|error|exception|traceback|실패했|failed|오류\s*분석", re.IGNORECASE)
_ORGANIZE_VERB = re.compile(r"모아|모으|놔줘|놓아|정리|복사")
_SUMMARY = re.compile(r"요약|정리해서\s*알려|간추려|핵심만")
# 명령 말투(동사)는 낱말 끝에 올 때만 지운다: '복사시험'·'정리노트' 같은 주제 이름은 그대로 둔다
_TOPIC_NOISE = re.compile(
    r"(?:관련된?|내용들?|파일들?|자료들?|문서들?|하나의|새\s*폴더(?:에|로)?|폴더(?:에|로|를)?|모아서|모아줘|모아|모으고|"
    r"놔줘|놓아줘|정리해서|정리해줘|정리|복사해서|복사해줘|복사|바탕\s*화면(?:에)?|좀|해줘|해\s*줘)"
    r"(?:을|를|은|는|이|가|에|로|으로)?(?=\s|$)"
)


@dataclass(frozen=True)
class Interpretation:
    intent: Intent
    topic: str
    message: str  # 사용자에게 보여 줄 한 줄 안내
    suggestion: str | None = None  # 지원 안 함일 때 대신 할 수 있는 일


def command_topic(text: str) -> str:
    """프로토타입 commandTopic과 같은 규칙: 명령 말투를 걷어 내고 주제만 남긴다."""
    t = _TOPIC_NOISE.sub(" ", text.replace('"', " ").replace("'", " "))
    t = re.sub(r"[을를에로은는]\s", " ", t + " ")
    return re.sub(r"\s+", " ", t).strip() or "관련 자료"


def classify(text: str) -> Interpretation:
    raw = text.strip()[:2000]
    if not raw:
        return Interpretation("search", "", "검색어 또는 명령을 입력하세요.")
    flat = re.sub(r"\s+", " ", raw)
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    # 1) 지원 안 함: 셸 명령 모양이거나 삭제·이동·실행류 동사
    if _SHELL.search(flat) or _UNSUPPORTED_WORDS.search(flat):
        moving = re.search(r"옮겨|옮기|이동|잘라", flat) is not None and "폴더" in flat
        return Interpretation(
            "unsupported",
            command_topic(flat),
            "이 작업은 지원하지 않습니다. 파일 삭제·이동·프로그램 실행·셸 명령은 하지 않습니다.",
            "원본은 그대로 두고 복사본으로 정리할까요?"
            if moving
            else "검색·요약·복사 정리·PC 상태·오류 분석을 할 수 있습니다.",
        )
    # 2) 오류 분석: 오류 낱말 + 여러 줄(로그) 또는 'Traceback' 같은 로그 모양
    if _ERROR.search(flat) and (
        len(lines) >= 2 or re.search(r"traceback|exception|error:", flat, re.IGNORECASE)
    ):
        return Interpretation(
            "analyze_error", "", "붙여 넣은 오류를 로컬 규칙으로 분석합니다. 입력은 저장하지 않습니다."
        )
    # 3) 상태
    if _STATUS.search(flat) and not _ORGANIZE_VERB.search(flat):
        return Interpretation("status", "", "PC 상태와 저장공간을 확인합니다.")
    # 4) 정리 복사: '폴더' + 모아·정리·복사
    if "폴더" in compact(flat) and _ORGANIZE_VERB.search(flat):
        topic = command_topic(flat)
        return Interpretation(
            "organize_copy", topic, f"'{topic}' 관련 자료의 복사본을 새 폴더로 모으는 계획을 만듭니다."
        )
    # 5) 요약
    if _SUMMARY.search(flat):
        topic = re.sub(r"\s+", " ", _SUMMARY.sub(" ", command_topic(flat))).strip() or "관련 자료"
        return Interpretation("summarize", topic, f"'{topic}' 관련 자료를 요약합니다.")
    return Interpretation("search", flat, "검색 화면에서 찾습니다.")


def output_folder_name(topic: str, now: datetime) -> str:
    """Orbit_{주제}_{YYYYMMDD}: 금지 문자 제거, 주제 42자 제한 (앱 이름 변경 전에는 DropMyInfo_)."""
    safe = re.sub(r"[<>:\"/\\|?*]", " ", strip_invisible_name(topic))
    safe = re.sub(r"\s+", "_", safe.strip())[:42] or "관련_자료"
    return f"Orbit_{safe}_{now.strftime('%Y%m%d')}"


def plan_hash(intent: str, topic: str, targets: list[tuple[str, str]]) -> str:
    """계획 지문: 의도·주제·(자료 id, 버전 id) 목록. 대상 자료의 버전이 바뀌면 달라진다."""
    body = json.dumps(
        {"i": intent, "t": topic, "x": sorted(targets)}, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()
