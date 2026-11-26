"""검색 결합·집계·스니펫 (구현설계서 11.4, Phase 21).

chunk_score = Σ_경로 1 / (60 + rank_경로)                      # RRF
item_score  = max(chunk_score) + 0.3 × second_best(chunk_score) + M 경로(자료 단위) RRF
            + 0.02 (제목 compact 완전 일치) + 0.015 (파일명 일치) + 0.01 (태그·메모 일치) + 최근성 최대 0.003
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from dropmyinfo.domain.search_text import compact, normalize

RRF_K = 60
SNIPPET_RADIUS = 110
MAX_CHUNKS_PER_ITEM = 3


def rrf[K: Hashable](ranked: Mapping[str, Sequence[K]], k: int = RRF_K) -> dict[K, float]:
    """경로별 순위 목록(1위부터) → 합산 점수. 같은 경로 안 중복은 첫 순위만 센다."""
    scores: dict[K, float] = {}
    for ids in ranked.values():
        seen: set[K] = set()
        for rank, key in enumerate(ids, start=1):
            if key in seen:
                continue
            seen.add(key)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return scores


@dataclass(frozen=True)
class ItemMeta:
    title: str
    filename: str
    tags_notes: str
    saved_at: datetime


@dataclass
class ItemScore:
    item_id: Hashable
    score: float
    chunk_ids: list[Hashable] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def recency_boost(
    saved_at: datetime, now: datetime, max_boost: float = 0.003, half_life_days: float = 30
) -> float:
    age_days = max(0.0, (now - saved_at).total_seconds() / 86400)
    return max_boost * math.pow(0.5, age_days / half_life_days)


def aggregate[K: Hashable](
    chunk_scores: Mapping[K, float],
    chunk_item: Mapping[K, Hashable],
    meta_ranked: Sequence[Hashable],
    meta: Mapping[Hashable, ItemMeta],
    query: str,
    now: datetime,
) -> list[ItemScore]:
    """청크 점수를 자료 단위로 모으고 보정한다. 결과는 점수 내림차순, 자료마다 일치 청크 최대 3개."""
    per_item: dict[Hashable, list[tuple[float, K]]] = {}
    for cid, s in chunk_scores.items():
        per_item.setdefault(chunk_item[cid], []).append((s, cid))
    meta_rrf = {iid: 1.0 / (RRF_K + r) for r, iid in enumerate(dict.fromkeys(meta_ranked), start=1)}
    q_compact = compact(query)
    q_norm = normalize(query)
    out: list[ItemScore] = []
    for iid in set(per_item) | set(meta_rrf):
        chunks = sorted(per_item.get(iid, []), key=lambda x: -x[0])
        best = chunks[0][0] if chunks else 0.0
        second = chunks[1][0] if len(chunks) > 1 else 0.0
        score = best + 0.3 * second + meta_rrf.get(iid, 0.0)
        reasons: list[str] = []
        m = meta.get(iid)
        if m is not None and q_compact:
            if compact(m.title) == q_compact:
                score += 0.02
                reasons.append("title_exact")
            if q_compact in compact(m.filename):
                score += 0.015
                reasons.append("filename")
            if q_norm and q_norm in normalize(m.tags_notes):
                score += 0.01
                reasons.append("tags_notes")
            score += recency_boost(m.saved_at, now)
        out.append(ItemScore(iid, score, [c for _, c in chunks[:MAX_CHUNKS_PER_ITEM]], reasons))
    out.sort(key=lambda x: (-x.score, str(x.item_id)))
    return out


def snippet(text: str, terms: Sequence[str], radius: int = SNIPPET_RADIUS) -> str:
    """첫 일치 위치 앞뒤 radius자. 일치가 없으면 앞부분. 잘린 쪽에는 …을 붙인다."""
    flat = " ".join(text.split())
    low = flat.lower()
    pos = -1
    hit_len = 0
    for t in sorted((t for t in terms if t), key=len, reverse=True):
        i = low.find(t.lower())
        if i >= 0 and (pos < 0 or i < pos):
            pos, hit_len = i, len(t)
    if pos < 0:
        return flat[: radius * 2] + ("…" if len(flat) > radius * 2 else "")
    start = max(0, pos - radius)
    end = min(len(flat), pos + hit_len + radius)
    return ("…" if start > 0 else "") + flat[start:end] + ("…" if end < len(flat) else "")


def highlight_terms(query: str) -> list[str]:
    """화면에서 강조할 질의 단어 (공백 기준 단어 + 띄어쓰기 없는 전체). 짧은 1글자 영문은 뺀다."""
    words = [w for w in normalize(query).split(" ") if w and not (len(w) == 1 and w.isascii())]
    joined = "".join(words)
    out = list(dict.fromkeys(words + ([joined] if len(words) > 1 else [])))
    return out
