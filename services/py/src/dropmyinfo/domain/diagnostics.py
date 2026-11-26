"""오류 분석 규칙 (Phase 36, 구현설계서 13.2, DLG-AST-ERROR-001).

프로토타입 analyzeErrorText 규칙(권한·경로·시간 초과·메모리·Docker)을 서버로 옮겼다. 입력은 신뢰하지 않는 텍스트다.
- 저장하지 않고, 로그에 남기지 않고, 응답 후 버린다.
- 안의 명령·URL·지시는 실행하지 않는다. 결과 문구는 고정 문장에서만 고르고 입력을 그대로 되돌려주지 않는다
  (화면에 붙여 넣은 내용이 결과로 다시 렌더링되는 경로를 없앤다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_INPUT = 20_000


@dataclass(frozen=True)
class Rule:
    key: str
    pattern: re.Pattern[str]
    cause: str
    checks: tuple[str, ...]
    fix: str


RULES: tuple[Rule, ...] = (
    Rule(
        "permission",
        re.compile(r"permission|access (?:is )?denied|eacces|eperm|권한|denied|unauthorized|forbidden", re.I),
        "권한 또는 접근 제한 가능성이 있습니다.",
        (
            "대상 경로의 읽기·쓰기 권한",
            "파일이 다른 프로그램에서 열려 있는지",
            "관리자 권한이 필요한 위치인지",
        ),
        "권한이 있는 사용자 폴더로 옮겨 작업하거나 파일을 닫은 뒤 다시 시도하세요.",
    ),
    Rule(
        "not_found",
        re.compile(r"not found|enoent|no such file|찾을 수 없|없습니다|cannot find|does not exist|404", re.I),
        "파일·프로그램·경로를 찾지 못한 오류로 보입니다.",
        ("절대 경로와 파일 이름의 철자", "연결된 폴더가 그대로 있는지", "이름에 특수 문자나 공백이 있는지"),
        "경로를 다시 확인하고, 폴더를 다시 연결한 뒤 시도하세요.",
    ),
    Rule(
        "timeout",
        re.compile(r"timeout|timed out|시간 초과|deadline exceeded|etimedout", re.I),
        "시간 초과 오류로 보입니다.",
        ("네트워크 연결", "작업 크기(파일 크기·개수)", "응답 대기 시간과 재시도 횟수"),
        "작업을 나눠서 다시 시도하거나 잠시 뒤 다시 실행하세요.",
    ),
    Rule(
        "memory",
        re.compile(r"out of memory|memoryerror|oom|메모리|heap|cannot allocate|killed", re.I),
        "메모리 부족 가능성이 있습니다.",
        ("한 번에 처리하는 큰 파일 수", "동시에 돌아가는 작업 수", "PC의 남은 메모리"),
        "동시 작업 수를 줄이고 큰 파일은 나눠서 처리하세요.",
    ),
    Rule(
        "docker",
        re.compile(r"docker|container|compose|bind mount|port is already allocated|daemon", re.I),
        "Docker 또는 컨테이너 관련 오류로 보입니다.",
        ("Docker Desktop이 실행 중인지", "컨테이너 상태와 서비스 로그", "bind mount 경로와 포트 충돌"),
        "Docker Desktop을 다시 시작하고 scripts\\start.ps1로 서비스를 다시 띄우세요.",
    ),
)
UNKNOWN = (
    "알려진 오류 패턴과 정확히 일치하지 않습니다.",
    ("오류가 발생한 작업", "발생 시각", "파일 형식과 직전 동작"),
    "오류 전후 상황을 함께 확인하세요.",
)


@dataclass(frozen=True)
class Diagnosis:
    matched: list[str]
    cause: str
    checks: list[str]
    fix: str
    other_causes: list[str] = field(default_factory=list)
    truncated: bool = False


def analyze_error(text: str) -> Diagnosis:
    body = text[:MAX_INPUT]
    hits = [r for r in RULES if r.pattern.search(body)]
    if not hits:
        cause, checks, fix = UNKNOWN
        return Diagnosis([], cause, list(checks), fix, truncated=len(text) > MAX_INPUT)
    first = hits[0]
    return Diagnosis(
        matched=[r.key for r in hits],
        cause=first.cause,
        checks=list(first.checks),
        fix=first.fix,
        other_causes=[r.cause for r in hits[1:]],
        truncated=len(text) > MAX_INPUT,
    )
