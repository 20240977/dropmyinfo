"""청크 분할과 토큰화 (Phase 19, 구현설계서 10.4·11.1·11.2)."""

from __future__ import annotations

from uuid import UUID, uuid4

from hypothesis import given, settings
from hypothesis import strategies as st

from dropmyinfo.domain.chunking import chunk_blocks, limits, split_long
from dropmyinfo.domain.document import Block
from dropmyinfo.domain.search_text import (
    compact,
    hangul_bigrams,
    index_tokens,
    normalize,
    query_terms,
    token_string,
)


def blk(text: str, loc: dict[str, object] | None = None, kind: str = "paragraph") -> tuple[UUID, Block]:
    return uuid4(), Block(kind, text, loc or {"type": "text_lines", "start": 1, "end": 1})


# ── 정규화·토큰 ──────────────────────────────────────────────


def test_normalize_and_compact() -> None:
    assert normalize("  ＴＣＰ\t서버\n\n구현 ") == "tcp 서버 구현"
    assert compact("네트워크 프로그래밍 - 과제 #1") == "네트워크프로그래밍과제1"


def test_spacing_insensitive_token_sets_are_identical() -> None:
    assert set(index_tokens("네트워크 프로그래밍")) == set(index_tokens("네트워크프로그래밍"))
    assert hangul_bigrams("네트워크프로그래밍") == [
        "네트",
        "트워",
        "워크",
        "크프",
        "프로",
        "로그",
        "그래",
        "래밍",
    ]


def test_mixed_words_keep_latin_and_digits() -> None:
    toks = index_tokens("TCP서버 12월 3일 마감, socket API")
    assert {"tcp", "12", "3", "socket", "api", "서버", "마감"} <= set(toks)
    assert "월" in toks or "2월" not in toks  # 한 글자 한글 구간은 그 글자 하나


def test_tokens_are_tsvector_safe() -> None:
    s = token_string("O'Reilly & <script> 'quote' : 콜론 | 파이프 ! 느낌표")
    assert all(ch.isalnum() or ch == " " for ch in s)
    assert query_terms("소켓 소켓 서버") == [
        "소켓",
        "켓소",
        "켓서",
        "서버",
    ]  # 띄어쓰기 무시 bigram, 중복 제거


@given(st.text(alphabet=st.sampled_from("가나다라마바사 abc123 \n"), max_size=60))
def test_spacing_never_changes_hangul_bigrams(text: str) -> None:
    hangul_only = "".join(c for c in text if "가" <= c <= "힣" or c == " ")
    assert set(hangul_bigrams(compact(hangul_only))) == set(
        hangul_bigrams(compact(hangul_only.replace(" ", "")))
    )


# ── 청크 분할 ────────────────────────────────────────────────


def test_limits_by_language() -> None:
    assert limits("가나다라 " * 50) == (900, 1500)
    assert limits("hello world " * 50) == (1600, 2700)


def test_short_blocks_merge_under_same_heading_and_track_lines() -> None:
    h = blk("Intro", {"type": "docx_block", "index": 0, "heading_path": ["Intro"]}, "heading")
    a = blk("첫 문단", {"type": "docx_block", "index": 1, "heading_path": ["Intro"]})
    b = blk("둘째 문단", {"type": "docx_block", "index": 2, "heading_path": ["Intro"]})
    h2 = blk("Detail", {"type": "docx_block", "index": 3, "heading_path": ["Intro", "Detail"]}, "heading")
    c = blk("셋째 문단", {"type": "docx_block", "index": 4, "heading_path": ["Intro", "Detail"]})
    chunks = chunk_blocks([h, a, b, h2, c])
    assert [ch.text for ch in chunks] == ["Intro\n첫 문단\n둘째 문단", "Detail\n셋째 문단"]
    assert chunks[0].block_ids == [h[0], a[0], b[0]]
    assert chunks[1].heading_path == "Intro > Detail"
    assert chunks[1].embedding_input("보고서") == "passage: 보고서 > Intro > Detail\nDetail\n셋째 문단"

    lines = chunk_blocks(
        [
            blk("1행", {"type": "text_lines", "start": 1, "end": 1}),
            blk("3~4행", {"type": "text_lines", "start": 3, "end": 4}),
        ]
    )
    assert lines[0].location == {"type": "text_lines", "start": 1, "end": 4}


def test_pages_and_slides_are_not_merged() -> None:
    chunks = chunk_blocks(
        [
            blk("1쪽", {"type": "pdf_page", "page": 1}),
            blk("2쪽", {"type": "pdf_page", "page": 2}),
            blk("슬", {"type": "slide", "slide": 1, "part": "body"}),
            blk("메모", {"type": "slide", "slide": 1, "part": "notes"}),
        ]
    )
    assert [c.location.get("page") or c.location.get("slide") for c in chunks] == [1, 2, 1, 1]
    assert len(chunks) == 4


def test_long_paragraph_split_with_overlap() -> None:
    sentence = "소켓 서버는 클라이언트 요청을 받아 처리한다. "
    text = sentence * 120  # 약 3,000자
    pieces = split_long(text.strip(), 900, 1500)
    assert len(pieces) >= 3
    assert all(len(p) <= 1500 for p in pieces)
    # 겹침: 앞 조각의 마지막 문장이 다음 조각 앞에 다시 나온다
    last_sentence = pieces[0].split(". ")[-1]
    assert pieces[1].startswith(last_sentence[:10])


def test_sheet_ranges_repeat_header_and_prefix() -> None:
    header = "이름 | 점수 | 비고"
    rows = [f"학생{i} | {i} | {'설명' * 20}" for i in range(200)]
    b = blk(
        "\n".join([header, *rows]),
        {"type": "sheet_range", "sheet": "성적", "range": "A2:C201"},
        "sheet_range",
    )
    chunks = chunk_blocks([blk("앞 문단"), b])
    tables = [c for c in chunks if c.location["type"] == "sheet_range"]
    assert len(tables) > 1
    assert all(c.text.startswith(f"[성적!A2:C201] {header}\n") for c in tables)
    assert all(len(c.text) <= 1500 for c in tables)
    assert chunks[0].text == "앞 문단"  # 표는 다른 블록과 합치지 않는다


_LOCS = st.sampled_from(
    [
        {"type": "pdf_page", "page": 1},
        {"type": "pdf_page", "page": 2},
        {"type": "slide", "slide": 3, "part": "body"},
        {"type": "text_lines", "start": 1, "end": 2},
        {"type": "docx_block", "index": 0, "heading_path": ["A"]},
    ]
)
_TEXT = st.text(alphabet=st.sampled_from("가나다 라마. abc\n"), min_size=0, max_size=4000)
_KIND = st.sampled_from(["paragraph", "heading", "table", "list"])


@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(_TEXT, _LOCS, _KIND), max_size=25))
def test_every_chunk_maps_back_to_blocks_and_every_block_is_covered(
    spec: list[tuple[str, dict[str, object], str]],
) -> None:
    blocks = [(uuid4(), Block(kind, text, dict(loc))) for text, loc, kind in spec]
    chunks = chunk_blocks(blocks)
    ids = {bid for bid, _ in blocks}
    covered: set[UUID] = set()
    for c in chunks:
        assert c.block_ids, "청크는 항상 원본 블록을 가리킨다"
        assert set(c.block_ids) <= ids
        assert c.text.strip()
        assert len(c.text) <= 2700 + 40
        assert c.location.get("type")
        covered |= set(c.block_ids)
    assert covered == {bid for bid, b in blocks if b.text.strip()}
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
