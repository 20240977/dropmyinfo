"""검색용 정규화와 토큰화 (구현설계서 11.1·11.2, D-IMP-09).

- normalize: NFKC + 소문자 + 공백 정리. 표시·trigram 비교에 쓴다.
- compact: 영문·숫자·한글만 남기고 공백까지 지운다. 띄어쓰기를 무시한 비교에 쓴다.
- index_tokens: tsvector('simple')에 넣을 토큰.
  · 한글이 없는 단어(영문·숫자)는 단어 그대로
  · 한글은 단어 대신 bigram만 쓴다. bigram은 compact 문자열(띄어쓰기 제거)에서 뽑으므로
    "네트워크 프로그래밍"과 "네트워크프로그래밍"의 한글 토큰 집합이 같다.
  · 한 글자 한글 구간은 그 글자 하나를 토큰으로 남긴다.
"""

from __future__ import annotations

import re
import unicodedata

_SPACE = re.compile(r"\s+")
_NON_KEY = re.compile(r"[^0-9a-z가-힣]+")
_WORD = re.compile(r"[0-9a-z가-힣]+")
_HANGUL_RUN = re.compile(r"[가-힣]+")
_HAS_HANGUL = re.compile(r"[가-힣]")


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    return _SPACE.sub(" ", t).strip()


def compact(text: str) -> str:
    return _NON_KEY.sub("", normalize(text))


def hangul_bigrams(text: str) -> list[str]:
    """한글 연속 구간마다 2글자씩 겹쳐 뽑는다. 한 글자 구간은 그대로."""
    out: list[str] = []
    for run in _HANGUL_RUN.findall(text):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
    return out


def index_tokens(text: str) -> list[str]:
    """순서를 유지한 토큰 목록 (중복 허용 → ts_rank_cd가 빈도를 반영)."""
    norm = normalize(text)
    tokens = [w for w in _WORD.findall(norm) if not _HAS_HANGUL.search(w)]
    # 한글 섞인 단어(예: '12월', 'tcp서버')의 영문·숫자 부분도 단어로 남긴다
    for w in _WORD.findall(norm):
        if _HAS_HANGUL.search(w):
            tokens.extend(p for p in re.findall(r"[0-9a-z]+", w))
    tokens.extend(hangul_bigrams(compact(norm)))
    return tokens


def token_string(text: str, limit: int = 200_000) -> str:
    """to_tsvector('simple', ...)에 그대로 넣을 공백 구분 문자열. 토큰은 [0-9a-z가-힣]만 있어 안전하다."""
    return " ".join(index_tokens(text[:limit]))


def query_terms(query: str) -> list[str]:
    """질의 토큰 (중복 제거, 순서 유지). 검색 Phase에서 tsquery를 만들 때 쓴다."""
    return list(dict.fromkeys(index_tokens(query)))


def search_field_values(title: str, filename: str, path: str, tags: list[str], notes: str) -> dict[str, str]:
    """자료 단위 메타데이터 검색 필드(item_search_fields). 가중치: 제목 A, 파일명·경로 B, 태그·메모 C."""
    return {
        "title_norm": normalize(title),
        "filename_norm": normalize(filename),
        "path_norm": normalize(path),
        "tags_norm": normalize(" ".join(tags)),
        "notes_norm": normalize(notes),
        "tok_a": token_string(title),
        "tok_b": token_string(f"{filename} {path}"),
        "tok_c": token_string(" ".join(tags) + " " + notes),
    }


# ── 자연어 질문의 내용어 (키워드 AND 단계용) ──────────────────────
# "과제에서 무엇을 구현해야 해?" → ["과제", "구현"]: 조사·어미·의문사를 빼야 AND 검색이 자연스러운 질문에도 맞는다
_JOSA = sorted(
    ["에서는", "에서", "에게", "으로", "부터", "까지", "처럼", "보다", "하고", "이랑", "이나", "랑", "로", "을", "를",
     "이", "가", "은", "는", "의", "도", "만", "와", "과", "에", "께"],
    key=len,
    reverse=True,
)  # fmt: skip
_ENDINGS = sorted(
    ["해야해", "해야", "했던", "했어", "하는", "할까", "인가요", "인가", "이야", "나요", "해요", "했나", "해줘", "줘", "해", "야", "요"],
    key=len,
    reverse=True,
)  # fmt: skip
_STOP = frozenset(
    {"무엇", "뭐", "뭘", "무슨", "언제", "어디", "어디서", "어떻게", "왜", "누구", "얼마", "얼마나", "있어", "있나",
     "알려", "알려줘", "해", "했던", "하는", "할", "대해", "대한", "관련", "것", "거", "좀", "그", "이", "저",
     "안", "때", "수", "등", "잘", "봐", "돼"}
)  # fmt: skip


def _strip(word: str, suffixes: list[str]) -> str:
    for suf in suffixes:
        if word.endswith(suf) and len(word) - len(suf) >= 2:
            return word[: -len(suf)]
    return word


def content_words(query: str) -> list[str]:
    out: list[str] = []
    for raw in normalize(query).split(" "):
        w = re.sub(r"[^0-9a-z가-힣]", "", raw)
        if not w or w in _STOP:
            continue
        if _HAS_HANGUL.search(w):
            w = _strip(_strip(w, _ENDINGS), _JOSA)
        if w and w not in _STOP:
            out.append(w)
    return out
