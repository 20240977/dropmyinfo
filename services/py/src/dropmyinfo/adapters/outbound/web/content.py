"""웹 본문·YouTube를 공통 문서 모델로 (구현설계서 7.7·10.3, Phase 23).

- HTML: trafilatura로 본문 문단과 제목·작성자·게시일 추출. 스크립트·광고·메뉴는 버린다.
- YouTube: yt-dlp(--skip-download 해당, 다운로드 없음)로 메타데이터와 공개 자막만. 자막은 30초 구간으로 묶어
  media_time 위치를 단다. 자막이 없으면 메타데이터만 검색된다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from dropmyinfo.domain.document import Block, NormalizedDocument

SEGMENT_SECONDS = 30
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}
SUB_LANGS = ("ko", "en")


def _meta_blocks(fields: dict[str, str | None]) -> list[Block]:
    labels = {
        "title": "제목",
        "author": "작성자",
        "published": "게시일",
        "fetched_at": "수집일",
        "url": "주소",
    }
    return [
        Block("metadata", f"{labels[k]}: {v}", {"type": "metadata", "field": k}, {"field": k, "value": v})
        for k, v in fields.items()
        if v
    ]


def html_document(html: bytes, url: str, fetched_at: float) -> NormalizedDocument:
    import trafilatura

    text = html.decode("utf-8", errors="replace")
    res = trafilatura.bare_extraction(
        text, url=url, with_metadata=True, include_comments=False, include_tables=True
    )
    data: dict[str, Any] = (res.as_dict() if hasattr(res, "as_dict") else res) or {}  # type: ignore[union-attr]
    body = str(data.get("text") or "")
    paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
    meta = {
        "title": data.get("title"),
        "author": data.get("author"),
        "published": data.get("date"),
        "fetched_at": datetime.fromtimestamp(fetched_at, UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "url": url,
    }
    blocks = _meta_blocks(meta) + [
        Block("paragraph", p, {"type": "web_paragraph", "index": i + 1}) for i, p in enumerate(paragraphs)
    ]
    warnings = () if paragraphs else ("페이지에서 본문을 찾지 못했습니다. 제목·주소로만 검색됩니다.",)
    return NormalizedDocument(
        blocks=tuple(blocks),
        title_hint=meta["title"],
        metadata={"web": {k: v for k, v in meta.items() if v}},
        warnings=warnings,
    )


# ── YouTube ──────────────────────────────────────────────


def youtube_id(url: str) -> str | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return None
    if host == "youtu.be":
        vid = parts.path.strip("/").split("/")[0]
    elif parts.path.startswith(("/shorts/", "/live/", "/embed/")):
        vid = parts.path.split("/")[2]
    else:
        vid = (parse_qs(parts.query).get("v") or [""])[0]
    return vid if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid or "") else None


def youtube_info(url: str) -> dict[str, Any]:
    """yt-dlp로 메타데이터만 (영상·자막 파일 다운로드 없음). YouTube 처리기만 허용한다."""
    from yt_dlp import YoutubeDL

    opts = {
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "allowed_extractors": ["youtube"],
        "ignore_no_formats_error": True,  # 영상 형식은 필요 없다 (메타데이터·자막만)
        "socket_timeout": 20,
    }
    with YoutubeDL(opts) as ydl:
        info: dict[str, Any] = ydl.extract_info(url, download=False) or {}
    return info


def pick_subtitle(info: dict[str, Any]) -> tuple[str, str] | None:
    """(언어, json3 자막 URL). 사람이 단 자막을 자동 자막보다 먼저 고른다."""
    for source in ("subtitles", "automatic_captions"):
        tracks: dict[str, list[dict[str, Any]]] = info.get(source) or {}
        for lang in SUB_LANGS:
            for key in (lang, f"{lang}-orig"):
                for t in tracks.get(key, []):
                    if t.get("ext") == "json3" and t.get("url"):
                        return key, str(t["url"])
    return None


def parse_json3(raw: bytes) -> list[tuple[float, float, str]]:
    """(시작초, 끝초, 글자) 목록."""
    data = json.loads(raw.decode("utf-8", errors="replace"))
    out: list[tuple[float, float, str]] = []
    for ev in data.get("events", []):
        segs = ev.get("segs") or []
        text = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if not text:
            continue
        start = float(ev.get("tStartMs", 0)) / 1000
        out.append((start, start + float(ev.get("dDurationMs", 0)) / 1000, text))
    return out


def group_segments(segments: list[tuple[float, float, str]], seconds: int = SEGMENT_SECONDS) -> list[Block]:
    groups: dict[int, list[tuple[float, float, str]]] = {}
    for s in segments:
        groups.setdefault(int(s[0] // seconds), []).append(s)
    blocks = []
    for key in sorted(groups):
        g = groups[key]
        blocks.append(
            Block(
                "paragraph",
                " ".join(t for _, _, t in g),
                {"type": "media_time", "start_s": int(g[0][0]), "end_s": int(max(e for _, e, _ in g))},
            )
        )
    return blocks


def youtube_document(
    url: str, info: dict[str, Any], fetch_subtitle: Callable[[str], bytes], fetched_at: float
) -> NormalizedDocument:
    upload = str(info.get("upload_date") or "")
    published = f"{upload[:4]}-{upload[4:6]}-{upload[6:8]}" if len(upload) == 8 else None
    meta = {
        "title": info.get("title"),
        "author": info.get("uploader") or info.get("channel"),
        "published": published,
        "fetched_at": datetime.fromtimestamp(fetched_at, UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "url": url,
    }
    blocks = _meta_blocks(meta)
    desc = str(info.get("description") or "").strip()
    if desc:
        blocks.append(Block("paragraph", desc[:5000], {"type": "metadata", "field": "description"}))
    warnings: tuple[str, ...] = ()
    sub = pick_subtitle(info)
    if sub is None:
        warnings = ("공개 자막이 없어 제목·설명만 검색됩니다.",)
    else:
        try:
            blocks.extend(group_segments(parse_json3(fetch_subtitle(sub[1]))))
        except Exception:  # 자막 형식이 바뀌어도 메타데이터는 남긴다
            warnings = ("자막을 읽지 못해 제목·설명만 검색됩니다.",)
    return NormalizedDocument(
        blocks=tuple(blocks),
        title_hint=meta["title"],
        metadata={
            "web": {k: v for k, v in meta.items() if v},
            "youtube": {"duration": info.get("duration"), "subtitle": sub[0] if sub else None},
        },
        warnings=warnings,
    )
