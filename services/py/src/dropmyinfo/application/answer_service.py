"""근거 기반 질문 답변·자료 비교·답변 메모 저장 (Phase 29~30, 구현설계서 12.3, FR-RAG-001~007).

1) 근거 청크를 먼저 확정한다. 질문은 검색(키워드·의미 경로로 찾은 청크만), 비교는 고른 자료의 본문 조각.
   근거가 없으면 생성하지 않는다(FR-RAG-004).
2) 전송 통제(동의·민감 자료)를 통과해야 보낸다(AiService).
3) answers에 근거를 먼저 저장하고(FR-RAG-002) 스트리밍으로 생성한다.
4) 끝나면 허용하지 않은 인용·외부 링크를 지우고 결과를 저장한다(FR-RAG-003, AT-06).
5) 끝난 답변은 출처 링크를 붙여 메모로 저장할 수 있다(FR-RAG-006). 상세에 모델·생성 시각을 보여 준다(FR-RAG-007).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from dropmyinfo.application.ai_service import AiService, Purpose
from dropmyinfo.application.ports.ai import AiError, GenerativeAI
from dropmyinfo.domain.rag import (
    COMPARE_INSTRUCTIONS,
    INSTRUCTIONS,
    MAX_EVIDENCE,
    NO_EVIDENCE_MESSAGE,
    Evidence,
    build_prompt,
    check_citations,
    citations_by_item,
    location_query,
    select_balanced,
    select_evidence,
)

STRONG_SIM = 0.85  # 의미 경로만으로 근거가 되는 유사도 (e5-base는 무관한 짧은 글도 0.82 안팎이 나온다)
COMPARE_MIN, COMPARE_MAX = 2, 5
COMPARE_DEFAULT_FOCUS = "선택한 자료의 공통점과 차이점을 정리해 주세요."


def is_evidence(paths: list[str], sim: float | None) -> bool:
    """질문 근거 판정 (FR-RAG-004): 단어가 모두 맞거나(K), 의미가 아주 가깝거나,
    의미가 가깝고(V) 단어도 일부 맞아야(KO) 한다. 오타 유사도(T)·파일명만 맞은 것은 근거가 아니다."""
    p = set(paths)
    return "K" in p or (sim is not None and sim >= STRONG_SIM) or ("V" in p and "KO" in p)


@dataclass(frozen=True)
class Prepared:
    question: str
    scope: dict[str, Any]
    evidence: list[dict[str, Any]]  # 화면용 근거 카드 (label, chunk_id, item_id, title, location, snippet …)
    item_ids: list[UUID]
    chunk_ids: list[UUID]
    no_evidence: bool
    kind: str = "ask"


class AnswerRepository(Protocol):
    async def chunk_texts(self, chunk_ids: list[str]) -> dict[str, str]: ...

    async def item_chunks(self, item_ids: list[str], per_item: int) -> list[dict[str, Any]]: ...

    async def create(
        self,
        query_hash: str,
        scope: dict[str, Any],
        state: str,
        evidence: list[UUID],
        now: datetime,
        *,
        kind: str = "ask",
        question: str | None = None,
        cards: list[dict[str, Any]] | None = None,
    ) -> UUID: ...

    async def complete(
        self, answer_id: UUID, state: str, markdown: str | None, citations: dict[str, Any], model: str | None
    ) -> None: ...

    async def get(self, answer_id: UUID) -> dict[str, Any] | None: ...

    async def set_note(self, answer_id: UUID, note_item_id: UUID) -> None: ...


Search = Callable[[str, dict[str, Any]], Awaitable[Any]]
CreateNote = Callable[[str | None, str, list[str]], Awaitable[dict[str, Any]]]


def _card(chunk_id: str, item: dict[str, Any], m: dict[str, Any]) -> dict[str, Any]:
    return {
        "chunk_id": chunk_id,
        "item_id": item["id"],
        "title": item["display_title"],
        "ext": item["ext"],
        "location": m["location"],
        "location_label": m["location_label"],
        "block_id": m["block_id"],
        "snippet": m["snippet"],
    }


class AnswerService:
    def __init__(
        self,
        search: Search,
        repo: AnswerRepository,
        ai: GenerativeAI,
        guard: AiService,
        clock: Callable[[], datetime],
        create_note: CreateNote | None = None,
    ) -> None:
        self._search = search
        self._repo = repo
        self._ai = ai
        self._guard = guard
        self._clock = clock
        self._create_note = create_note

    # ── 근거 확정 ──────────────────────────────────────────

    async def prepare(self, question: str, scope: dict[str, Any]) -> Prepared:
        question = question.strip()[:1000]
        if not question:
            raise AiError("AI_BAD_REQUEST", "질문을 입력하세요.", 400)
        outcome = await self._search(question, scope)
        candidates: list[Evidence] = []
        cards: dict[str, dict[str, Any]] = {}
        for item in outcome.items:
            for m in item["matches"]:
                if not is_evidence(
                    outcome.chunk_paths.get(m["chunk_id"], []), outcome.chunk_sims.get(m["chunk_id"])
                ):
                    continue
                cards[m["chunk_id"]] = _card(m["chunk_id"], item, m)
                candidates.append(
                    Evidence("", m["chunk_id"], item["id"], item["display_title"], m["location_label"], "")
                )
        texts = await self._repo.chunk_texts([c.chunk_id for c in candidates])
        chosen = select_evidence(
            [
                Evidence(c.label, c.chunk_id, c.item_id, c.title, c.location_label, texts.get(c.chunk_id, ""))
                for c in candidates
                if texts.get(c.chunk_id)
            ]
        )
        return self._prepared(question, scope, chosen, cards, "ask")

    async def prepare_compare(self, item_ids: list[UUID], focus: str | None) -> Prepared:
        """비교 근거 (FR-RAG-005): 자료마다 관점(focus)과 맞는 조각을 먼저, 모자라면 앞부분 조각으로 채워 번갈아 고른다."""
        ids = list(dict.fromkeys(str(i) for i in item_ids))
        if not COMPARE_MIN <= len(ids) <= COMPARE_MAX:
            raise AiError("AI_BAD_REQUEST", f"비교할 자료를 {COMPARE_MIN}~{COMPARE_MAX}개 고르세요.", 400)
        question = (focus or "").strip()[:500] or COMPARE_DEFAULT_FOCUS
        scope = {"type": "compare", "item_ids": ids, "focus": (focus or "").strip()[:500] or None}
        per_item = math.ceil(MAX_EVIDENCE / len(ids))
        cards: dict[str, dict[str, Any]] = {}
        groups: dict[str, list[str]] = {i: [] for i in ids}
        if focus and focus.strip():
            outcome = await self._search(question, {"type": "item", "item_ids": ids})
            for item in outcome.items:
                for m in item["matches"]:
                    if item["id"] in groups and len(groups[item["id"]]) < per_item:
                        cards[m["chunk_id"]] = _card(m["chunk_id"], item, m)
                        groups[item["id"]].append(m["chunk_id"])
        for row in await self._repo.item_chunks(ids, per_item):
            g = groups.get(row["item_id"])
            if g is None or len(g) >= per_item or row["chunk_id"] in cards:
                continue
            cards[row["chunk_id"]] = _card(
                row["chunk_id"], {"id": row["item_id"], "display_title": row["title"], "ext": row["ext"]}, row
            )
            g.append(row["chunk_id"])
        texts = await self._repo.chunk_texts(list(cards))
        evidence_groups = [
            [
                Evidence("", c, i, cards[c]["title"], cards[c]["location_label"], texts.get(c, ""))
                for c in groups[i]
                if texts.get(c)
            ]
            for i in ids
        ]
        with_text = sum(1 for g in evidence_groups if g)
        chosen = select_balanced(evidence_groups) if with_text >= COMPARE_MIN else []
        return self._prepared(question, scope, chosen, cards, "compare")

    def _prepared(
        self, question: str, scope: dict[str, Any], chosen: list[Evidence], cards: dict[str, Any], kind: str
    ) -> Prepared:
        evidence = [{"label": e.label, **cards[e.chunk_id]} for e in chosen]
        return Prepared(
            question=question,
            scope=scope,
            evidence=evidence,
            item_ids=list(dict.fromkeys(UUID(e.item_id) for e in chosen)),
            chunk_ids=[UUID(e.chunk_id) for e in chosen],
            no_evidence=not chosen,
            kind=kind,
        )

    # ── 생성 ──────────────────────────────────────────────

    async def ask(
        self, question: str, scope: dict[str, Any], confirmed: bool
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """SSE 이벤트를 돌려준다: answer.started·answer.delta·answer.completed·answer.no_evidence·answer.error.

        시작 전 오류(동의 필요·민감 자료 차단·미연결)는 AiError로 올린다 → HTTP 오류로 응답.
        """
        prep = await self.prepare(question, scope)
        async for ev in self._generate(prep, "question", INSTRUCTIONS, confirmed):
            yield ev

    async def compare(
        self, item_ids: list[UUID], focus: str | None, confirmed: bool
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """자료 비교: 이벤트는 ask와 같고, 완료 이벤트에 자료별 인용(by_item)과 인용 없는 자료가 더 붙는다."""
        prep = await self.prepare_compare(item_ids, focus)
        async for ev in self._generate(prep, "compare", COMPARE_INSTRUCTIONS, confirmed):
            yield ev

    async def _generate(
        self, prep: Prepared, purpose: Purpose, instructions: str, confirmed: bool
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        qhash = hashlib.sha256(prep.question.encode("utf-8")).hexdigest()
        if prep.no_evidence:
            await self._repo.create(
                qhash, prep.scope, "no_evidence", [], self._clock(), kind=prep.kind, question=prep.question
            )
            yield "answer.no_evidence", {"message": NO_EVIDENCE_MESSAGE}
            return
        preview = await self._guard.authorize_send(purpose, prep.item_ids, prep.chunk_ids, confirmed)
        status = await self._ai.status()
        if status.status != "connected" or not status.sharing:
            raise AiError(
                "AI_NOT_CONNECTED", "ChatGPT 플랜이 연결되어 있지 않습니다. 설정 > AI에서 연결하세요.", 409
            )
        created_at = self._clock()
        answer_id = await self._repo.create(
            qhash,
            prep.scope,
            "generating",
            prep.chunk_ids,
            created_at,
            kind=prep.kind,
            question=prep.question,
            cards=prep.evidence,
        )
        yield "answer.started", {"answer_id": str(answer_id), "evidence": prep.evidence}

        texts = await self._repo.chunk_texts([str(c) for c in prep.chunk_ids])
        chosen = [
            Evidence(
                e["label"],
                e["chunk_id"],
                e["item_id"],
                e["title"],
                e["location_label"],
                texts.get(e["chunk_id"], ""),
            )
            for e in prep.evidence
        ]
        sys_text, text = build_prompt(prep.question, chosen, instructions)
        parts: list[str] = []
        model = status.model
        try:
            async for name, data in self._ai.stream(sys_text, text):
                if name == "delta":
                    parts.append(str(data.get("text", "")))
                    yield "answer.delta", {"text": data.get("text", "")}
                elif name == "done":
                    model = data.get("model") or model
                    parts = [str(data.get("text", "".join(parts)))]
                elif name == "error":
                    raise AiError(
                        str(data.get("code")), str(data.get("message")), 503, bool(data.get("retryable"))
                    )
        except AiError as err:
            await self._repo.complete(answer_id, "failed", None, {"error": err.code}, model)
            await self._guard.record(
                purpose, prep.item_ids, preview, model, "limited" if err.code == "AI_LIMITED" else "error"
            )
            yield "answer.error", {"code": err.code, "message": err.message}
            return
        checked = check_citations("".join(parts), {e["label"] for e in prep.evidence})
        meta: dict[str, Any] = {
            "used": checked.citations,
            "removed": checked.removed,
            "removed_links": checked.removed_links,
            "uncited": checked.uncited,
        }
        if prep.kind == "compare":
            by_item = citations_by_item(checked.citations, chosen)
            meta["by_item"] = by_item
            meta["uncited_items"] = [i for i, cs in by_item.items() if not cs]
        await self._repo.complete(answer_id, "done", checked.markdown, meta, model)
        await self._guard.record(purpose, prep.item_ids, preview, model, "ok")
        yield (
            "answer.completed",
            {
                "answer_id": str(answer_id),
                "kind": prep.kind,
                "markdown": checked.markdown,
                "citations": checked.citations,
                "removed_citations": checked.removed,
                "removed_links": checked.removed_links,
                "uncited": checked.uncited,
                "by_item": meta.get("by_item"),
                "uncited_items": meta.get("uncited_items", []),
                "model": model,
                "created_at": created_at.isoformat(),
            },
        )

    # ── 답변 상세·메모 저장 ─────────────────────────────────

    async def get(self, answer_id: UUID) -> dict[str, Any]:
        row = await self._repo.get(answer_id)
        if row is None:
            raise AiError("ANSWER_NOT_FOUND", "답변을 찾을 수 없습니다.", 404)
        return row

    async def save_as_note(self, answer_id: UUID) -> dict[str, Any]:
        """끝난 답변을 출처 링크와 함께 메모로 저장한다. 다시 눌러도 메모를 하나만 만든다."""
        row = await self.get(answer_id)
        if row["state"] != "done" or not row.get("markdown"):
            raise AiError("ANSWER_NOT_READY", "끝난 답변만 메모로 저장할 수 있습니다.", 409)
        if row.get("note_item_id"):
            return {"item_id": row["note_item_id"], "created": False}
        if self._create_note is None:
            raise AiError("AI_BAD_REQUEST", "메모를 저장할 수 없습니다.", 500)
        title = ("비교: " if row["kind"] == "compare" else "") + (row.get("question") or "AI 답변")
        note = await self._create_note(title[:200], note_body(row), ["AI 답변"])
        await self._repo.set_note(answer_id, UUID(note["item_id"]))
        return {"item_id": note["item_id"], "created": True}


def note_body(row: dict[str, Any]) -> str:
    """메모 본문: 질문 · 답변 · 출처 목록(원문 위치 링크) · 모델과 생성 시각."""
    lines = []
    if row.get("question"):
        lines += [f"> {row['question']}", ""]
    lines += [row["markdown"], "", "## 출처", ""]
    for e in row.get("evidence") or []:
        where = f" · {e['location_label']}" if e.get("location_label") else ""
        link = f"/items/{e['item_id']}{location_query(e.get('location') or {}, e.get('block_id'))}"
        lines.append(f"- [{e['label']}] {e['title']}{where} — {link}")
    created = row.get("created_at")
    stamp = created.strftime("%Y-%m-%d %H:%M") if isinstance(created, datetime) else str(created or "")
    lines += ["", f"생성: {row.get('model') or 'ChatGPT'} · {stamp}"]
    return "\n".join(lines)
