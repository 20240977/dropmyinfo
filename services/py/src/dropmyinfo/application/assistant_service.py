"""컴퓨터 비서: 명령 해석·정리 계획·승인 (Phase 34, 구현설계서 7.5·13, FR-AST-001~003·008).

- interpret: 규칙 분류만 한다. 아무것도 실행하지 않는다.
- create_plan: organize_copy만 계획을 만든다. 대상은 11장 검색 상위 200개 중 근거가 있는 자료
  (파일명·제목·태그가 맞거나, 본문이 단어로 맞거나, 의미가 아주 가까운 것). 계획 지문(plan_hash)은 대상 자료의
  (id, 현재 버전)으로 만들고 10분 뒤 만료된다.
- approve: 지문이 요청과 같고, 지금 버전으로 다시 계산한 지문도 같아야 승인한다. 대상 자료가 바뀌었으면
  PLAN_HASH_MISMATCH로 거부하고 계획을 다시 만들게 한다. 승인은 한 번만 된다.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from dropmyinfo.application.answer_service import is_evidence
from dropmyinfo.domain.assistant import MAX_TARGETS, PLAN_TTL, classify, output_folder_name, plan_hash

META_REASONS = frozenset({"title_exact", "filename", "tags_notes"})


class AssistantError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass(frozen=True)
class PlanRow:
    id: UUID
    intent: str
    topic: str
    item_ids: list[UUID]
    version_ids: list[UUID]
    plan_hash: str
    state: str
    expires_at: datetime
    created_at: datetime


class AssistantRepository(Protocol):
    async def current_versions(self, item_ids: list[UUID]) -> dict[UUID, UUID]: ...

    async def targets(self, item_ids: list[UUID]) -> list[dict[str, Any]]: ...

    async def insert_plan(self, plan: PlanRow) -> None: ...

    async def get_plan(self, plan_id: UUID) -> PlanRow | None: ...

    async def approve(
        self,
        plan_id: UUID,
        expect_state: str,
        run_id: UUID,
        run_key: str,
        destination: str,
        folder: str,
        now: datetime,
    ) -> bool: ...

    async def set_plan_state(self, plan_id: UUID, state: str) -> None: ...

    async def get_run(self, run_id: UUID) -> dict[str, Any] | None: ...

    async def record_result(
        self,
        run_id: UUID,
        item_id: UUID,
        status: str,
        written_name: str | None,
        sha256: str | None,
        error: str | None,
    ) -> None: ...

    async def finish_run(self, run_id: UUID, state: str, now: datetime) -> None: ...


Search = Callable[[str, int], Awaitable[Any]]


def _target_ids(outcome: Any) -> list[UUID]:
    out: list[UUID] = []
    for item in outcome.items:
        meta = META_REASONS & set(item.get("match_reasons") or [])
        body = any(
            is_evidence(outcome.chunk_paths.get(m["chunk_id"], []), outcome.chunk_sims.get(m["chunk_id"]))
            for m in item.get("matches") or []
        )
        if meta or body:
            out.append(UUID(item["id"]))
    return out[:MAX_TARGETS]


class AssistantService:
    def __init__(self, search: Search, repo: AssistantRepository, clock: Callable[[], datetime]) -> None:
        self._search = search
        self._repo = repo
        self._clock = clock

    def interpret(self, text: str) -> dict[str, Any]:
        r = classify(text)
        return {"intent": r.intent, "topic": r.topic, "message": r.message, "suggestion": r.suggestion}

    async def create_plan(self, intent: str, topic: str) -> dict[str, Any]:
        if intent != "organize_copy":
            raise AssistantError("PLAN_UNSUPPORTED", "정리 복사 명령만 계획을 만들 수 있습니다.")
        topic = topic.strip()[:200]
        if not topic:
            raise AssistantError("PLAN_TOPIC_REQUIRED", "무엇을 모을지 주제를 입력하세요.")
        ids = _target_ids(await self._search(topic, MAX_TARGETS))
        versions = await self._repo.current_versions(ids)
        ids = [i for i in ids if i in versions]
        now = self._clock()
        row = PlanRow(
            id=uuid4(),
            intent=intent,
            topic=topic,
            item_ids=ids,
            version_ids=[versions[i] for i in ids],
            plan_hash=plan_hash(intent, topic, [(str(i), str(versions[i])) for i in ids]),
            state="proposed",
            expires_at=now + PLAN_TTL,
            created_at=now,
        )
        await self._repo.insert_plan(row)
        return await self._view(row)

    async def get_plan(self, plan_id: UUID) -> dict[str, Any]:
        row = await self._repo.get_plan(plan_id)
        if row is None:
            raise AssistantError("PLAN_NOT_FOUND", "정리 계획을 찾을 수 없습니다.", 404)
        return await self._view(row)

    async def approve(self, plan_id: UUID, given_hash: str, destination_label: str) -> dict[str, Any]:
        row = await self._repo.get_plan(plan_id)
        if row is None:
            raise AssistantError("PLAN_NOT_FOUND", "정리 계획을 찾을 수 없습니다.", 404)
        now = self._clock()
        if row.state != "proposed":
            raise AssistantError(
                "PLAN_ALREADY_USED", "이미 승인했거나 취소한 계획입니다. 새로 만드세요.", 409
            )
        if now >= row.expires_at:
            await self._repo.set_plan_state(plan_id, "expired")
            raise AssistantError("PLAN_EXPIRED", "계획이 만료되었습니다(10분). 다시 만드세요.", 409)
        if given_hash != row.plan_hash or await self._current_hash(row) != row.plan_hash:
            await self._repo.set_plan_state(plan_id, "invalidated")
            raise AssistantError(
                "PLAN_HASH_MISMATCH", "계획을 만든 뒤 대상 자료가 바뀌었습니다. 계획을 다시 만드세요.", 409
            )
        if not row.item_ids:
            raise AssistantError("PLAN_EMPTY", "복사할 자료가 없습니다.", 409)
        label = destination_label.strip()[:200] or "선택한 폴더"
        folder = output_folder_name(row.topic, now)
        run_id = uuid4()
        run_key = f"{plan_id}:{row.plan_hash[:16]}"
        if not await self._repo.approve(plan_id, "proposed", run_id, run_key, label, folder, now):
            raise AssistantError(
                "PLAN_ALREADY_USED", "이미 승인했거나 취소한 계획입니다. 새로 만드세요.", 409
            )
        return {
            "run_id": str(run_id),
            "run_key": run_key,
            "output_folder": folder,
            "item_ids": [str(i) for i in row.item_ids],
        }

    # ── 실행 기록 (Phase 35, FR-AST-004·009): 복사는 브라우저가 하고 서버는 파일별 결과만 남긴다 ──

    async def get_run(self, run_id: UUID) -> dict[str, Any]:
        run = await self._repo.get_run(run_id)
        if run is None:
            raise AssistantError("RUN_NOT_FOUND", "정리 실행 기록을 찾을 수 없습니다.", 404)
        return run

    async def record_result(
        self,
        run_id: UUID,
        item_id: UUID,
        status: str,
        written_name: str | None,
        sha256: str | None,
        error_code: str | None,
    ) -> None:
        run = await self.get_run(run_id)
        if run["state"] not in ("approved", "running", "partial", "failed"):  # 실패 항목 재시도 허용
            raise AssistantError("RUN_CLOSED", "이미 끝난 정리 실행입니다.", 409)
        if str(item_id) not in run["item_ids"]:
            raise AssistantError("RUN_ITEM_NOT_IN_PLAN", "승인한 계획에 없는 자료입니다.", 400)
        if status not in ("copied", "skipped_same", "failed"):
            raise AssistantError("RUN_BAD_STATUS", "알 수 없는 결과입니다.", 400)
        name = (written_name or "").strip()
        if status != "failed" and (not name or "/" in name or "\\" in name or name in (".", "..")):
            raise AssistantError("RUN_BAD_NAME", "파일 이름이 올바르지 않습니다.", 400)
        await self._repo.record_result(
            run_id, item_id, status, name or None, (sha256 or None), (error_code or "")[:60] or None
        )

    async def complete_run(self, run_id: UUID) -> dict[str, Any]:
        run = await self.get_run(run_id)
        results = run["results"]
        failed = sum(1 for r in results if r["status"] == "failed")
        done = sum(1 for r in results if r["status"] in ("copied", "skipped_same"))
        missing = len(run["item_ids"]) - len(results)
        state = "completed" if failed == 0 and missing == 0 else ("failed" if done == 0 else "partial")
        await self._repo.finish_run(run_id, state, self._clock())
        return await self.get_run(run_id)

    async def _current_hash(self, row: PlanRow) -> str:
        versions = await self._repo.current_versions(row.item_ids)
        if len(versions) != len(row.item_ids):  # 삭제된 대상이 있다
            return ""
        return plan_hash(row.intent, row.topic, [(str(i), str(versions[i])) for i in row.item_ids])

    async def _view(self, row: PlanRow) -> dict[str, Any]:
        now = self._clock()
        state = "expired" if row.state == "proposed" and now >= row.expires_at else row.state
        return {
            "id": str(row.id),
            "intent": row.intent,
            "topic": row.topic,
            "state": state,
            "plan_hash": row.plan_hash,
            "expires_at": row.expires_at.isoformat(),
            "output_folder": output_folder_name(row.topic, now),
            "targets": await self._repo.targets(row.item_ids),
        }
