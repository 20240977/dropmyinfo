"""근거 기반 질문 답변 (Phase 29, 구현설계서 12.3, FR-RAG-001~004).

1) 질문으로 검색해 근거 청크를 확정한다(키워드·의미 경로로 찾은 청크만). 없으면 생성하지 않는다(FR-RAG-004).
2) 전송 통제(동의·민감 자료)를 통과해야 보낸다(AiService).
3) answers에 근거를 먼저 저장하고(FR-RAG-002) 스트리밍으로 생성한다.
4) 끝나면 허용하지 않은 인용을 지우고 결과를 저장한다(FR-RAG-003).
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from dropmyinfo.application.ai_service import AiService
from dropmyinfo.application.ports.ai import AiError, GenerativeAI
from dropmyinfo.domain.rag import (
    NO_EVIDENCE_MESSAGE,
    Evidence,
    build_prompt,
    check_citations,
    select_evidence,
)

STRONG_SIM = 0.85  # 의미 경로만으로 근거가 되는 유사도 (e5-base는 무관한 짧은 글도 0.82 안팎이 나온다)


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


class AnswerRepository(Protocol):
    async def chunk_texts(self, chunk_ids: list[str]) -> dict[str, str]: ...

    async def create(
        self, query_hash: str, scope: dict[str, Any], state: str, evidence: list[UUID], now: datetime
    ) -> UUID: ...

    async def complete(
        self, answer_id: UUID, state: str, markdown: str | None, citations: dict[str, Any], model: str | None
    ) -> None: ...


Search = Callable[[str, dict[str, Any]], Awaitable[Any]]


class AnswerService:
    def __init__(
        self,
        search: Search,
        repo: AnswerRepository,
        ai: GenerativeAI,
        guard: AiService,
        clock: Callable[[], datetime],
    ) -> None:
        self._search = search
        self._repo = repo
        self._ai = ai
        self._guard = guard
        self._clock = clock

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
                cards[m["chunk_id"]] = {
                    "chunk_id": m["chunk_id"],
                    "item_id": item["id"],
                    "title": item["display_title"],
                    "ext": item["ext"],
                    "location": m["location"],
                    "location_label": m["location_label"],
                    "block_id": m["block_id"],
                    "snippet": m["snippet"],
                }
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
        evidence = [{"label": e.label, **cards[e.chunk_id]} for e in chosen]
        return Prepared(
            question=question,
            scope=scope,
            evidence=evidence,
            item_ids=list(dict.fromkeys(UUID(e.item_id) for e in chosen)),
            chunk_ids=[UUID(e.chunk_id) for e in chosen],
            no_evidence=not chosen,
        )

    async def ask(
        self, question: str, scope: dict[str, Any], confirmed: bool
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """SSE 이벤트를 돌려준다: answer.started·answer.delta·answer.completed·answer.no_evidence·answer.error.

        시작 전 오류(동의 필요·민감 자료 차단·미연결)는 AiError로 올린다 → HTTP 오류로 응답.
        """
        prep = await self.prepare(question, scope)
        qhash = hashlib.sha256(prep.question.encode("utf-8")).hexdigest()
        if prep.no_evidence:
            await self._repo.create(qhash, scope, "no_evidence", [], self._clock())
            yield "answer.no_evidence", {"message": NO_EVIDENCE_MESSAGE}
            return
        preview = await self._guard.authorize_send("question", prep.item_ids, prep.chunk_ids, confirmed)
        status = await self._ai.status()
        if status.status != "connected" or not status.sharing:
            raise AiError(
                "AI_NOT_CONNECTED", "ChatGPT 플랜이 연결되어 있지 않습니다. 설정 > AI에서 연결하세요.", 409
            )
        answer_id = await self._repo.create(qhash, scope, "generating", prep.chunk_ids, self._clock())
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
        instructions, text = build_prompt(prep.question, chosen)
        parts: list[str] = []
        model = status.model
        try:
            async for name, data in self._ai.stream(instructions, text):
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
                "question", prep.item_ids, preview, model, "limited" if err.code == "AI_LIMITED" else "error"
            )
            yield "answer.error", {"code": err.code, "message": err.message}
            return
        checked = check_citations("".join(parts), {e["label"] for e in prep.evidence})
        await self._repo.complete(
            answer_id,
            "done",
            checked.markdown,
            {"used": checked.citations, "removed": checked.removed, "uncited": checked.uncited},
            model,
        )
        await self._guard.record("question", prep.item_ids, preview, model, "ok")
        yield (
            "answer.completed",
            {
                "answer_id": str(answer_id),
                "markdown": checked.markdown,
                "citations": checked.citations,
                "removed_citations": checked.removed,
                "uncited": checked.uncited,
                "model": model,
            },
        )
