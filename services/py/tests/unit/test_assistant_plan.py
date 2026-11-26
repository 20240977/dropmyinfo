"""정리 계획 (Phase 34, 구현설계서 7.5): 대상 확정·지문·10분 만료·버전이 바뀌면 승인 거부·한 번만 승인."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from dropmyinfo.application.assistant_service import AssistantError, AssistantService, PlanRow


class Repo:
    def __init__(self, versions: dict[UUID, UUID]) -> None:
        self.versions = versions
        self.plans: dict[UUID, PlanRow] = {}
        self.runs: list[str] = []

    async def current_versions(self, ids: list[UUID]) -> dict[UUID, UUID]:
        return {i: self.versions[i] for i in ids if i in self.versions}

    async def targets(self, ids: list[UUID]) -> list[dict[str, Any]]:
        return [{"id": str(i)} for i in ids]

    async def insert_plan(self, plan: PlanRow) -> None:
        self.plans[plan.id] = plan

    async def get_plan(self, plan_id: UUID) -> PlanRow | None:
        return self.plans.get(plan_id)

    async def approve(
        self, plan_id: UUID, expect: str, run_id: UUID, key: str, d: str, f: str, now: datetime
    ) -> bool:
        p = self.plans[plan_id]
        if p.state != expect:
            return False
        self.plans[plan_id] = PlanRow(**{**p.__dict__, "state": "approved"})
        self.runs.append(key)
        return True

    async def set_plan_state(self, plan_id: UUID, state: str) -> None:
        p = self.plans[plan_id]
        if p.state == "proposed":
            self.plans[plan_id] = PlanRow(**{**p.__dict__, "state": state})


def outcome(hit: list[UUID], weak: list[UUID]) -> Any:
    items = [{"id": str(i), "match_reasons": ["filename"], "matches": []} for i in hit]
    items += [{"id": str(i), "match_reasons": [], "matches": [{"chunk_id": f"c{i}"}]} for i in weak]
    return SimpleNamespace(items=items, chunk_paths={f"c{i}": ["T"] for i in weak}, chunk_sims={})


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 27, 9, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def setup() -> tuple[AssistantService, Repo, Clock, list[UUID]]:
    a, b, weak = uuid4(), uuid4(), uuid4()
    repo = Repo({a: uuid4(), b: uuid4(), weak: uuid4()})
    clock = Clock()

    async def search(topic: str, limit: int) -> Any:
        return outcome([a, b], [weak])

    return AssistantService(search, repo, clock), repo, clock, [a, b, weak]


def test_plan_targets_only_items_with_real_match() -> None:
    s, _repo, _c, (a, b, _weak) = setup()
    plan = asyncio.run(s.create_plan("organize_copy", "네트워크 과제"))
    assert [t["id"] for t in plan["targets"]] == [str(a), str(b)]  # 오타 유사도로만 맞은 자료는 뺀다
    assert plan["state"] == "proposed" and len(plan["plan_hash"]) == 64
    assert plan["output_folder"] == "DropMyInfo_네트워크_과제_20261127"


def test_approve_once_then_reject() -> None:
    s, repo, _c, _ = setup()
    plan = asyncio.run(s.create_plan("organize_copy", "과제"))
    pid = UUID(plan["id"])
    run = asyncio.run(s.approve(pid, plan["plan_hash"], "바탕 화면"))
    assert run["output_folder"].startswith("DropMyInfo_과제_") and len(run["item_ids"]) == 2
    with pytest.raises(AssistantError) as e:
        asyncio.run(s.approve(pid, plan["plan_hash"], "바탕 화면"))
    assert e.value.code == "PLAN_ALREADY_USED" and len(repo.runs) == 1


def test_version_change_after_plan_rejects_approval() -> None:
    s, repo, _c, (a, _b, _w) = setup()
    plan = asyncio.run(s.create_plan("organize_copy", "과제"))
    repo.versions[a] = uuid4()  # 계획 뒤 자료 수정(새 버전)
    with pytest.raises(AssistantError) as e:
        asyncio.run(s.approve(UUID(plan["id"]), plan["plan_hash"], "x"))
    assert e.value.code == "PLAN_HASH_MISMATCH" and e.value.status == 409
    assert repo.plans[UUID(plan["id"])].state == "invalidated"


def test_wrong_hash_and_expiry() -> None:
    s, _repo, clock, _ = setup()
    plan = asyncio.run(s.create_plan("organize_copy", "과제"))
    with pytest.raises(AssistantError) as e:
        asyncio.run(s.approve(UUID(plan["id"]), "0" * 64, "x"))
    assert e.value.code == "PLAN_HASH_MISMATCH"
    plan2 = asyncio.run(s.create_plan("organize_copy", "과제"))
    clock.now += timedelta(minutes=10)
    assert asyncio.run(s.get_plan(UUID(plan2["id"])))["state"] == "expired"
    with pytest.raises(AssistantError) as e2:
        asyncio.run(s.approve(UUID(plan2["id"]), plan2["plan_hash"], "x"))
    assert e2.value.code == "PLAN_EXPIRED"


def test_only_organize_copy_makes_plans() -> None:
    s, *_ = setup()
    with pytest.raises(AssistantError):
        asyncio.run(s.create_plan("search", "과제"))
    assert s.interpret("rm -rf /")["intent"] == "unsupported"


# ── 실행 기록 (Phase 35) ────────────────────────────────


class RunRepo(Repo):
    def __init__(self, versions: dict[UUID, UUID]) -> None:
        super().__init__(versions)
        self.run: dict[str, Any] | None = None
        self.items: dict[UUID, dict[str, Any]] = {}

    async def approve(
        self, plan_id: UUID, expect: str, run_id: UUID, key: str, d: str, f: str, now: datetime
    ) -> bool:
        ok = await super().approve(plan_id, expect, run_id, key, d, f, now)
        if ok:
            p = self.plans[plan_id]
            self.run = {"id": str(run_id), "state": "approved", "item_ids": [str(i) for i in p.item_ids]}
        return ok

    async def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        if self.run is None or self.run["id"] != str(run_id):
            return None
        return {**self.run, "results": [{"item_id": str(k), **v} for k, v in self.items.items()]}

    async def record_result(
        self, run_id: UUID, item_id: UUID, status: str, name: Any, sha: Any, err: Any
    ) -> None:
        self.items[item_id] = {"status": status, "written_name": name}
        assert self.run is not None
        self.run["state"] = "running"

    async def finish_run(self, run_id: UUID, state: str, now: datetime) -> None:
        assert self.run is not None
        self.run["state"] = state


def run_setup() -> tuple[AssistantService, RunRepo, list[UUID], dict[str, Any]]:
    a, b = uuid4(), uuid4()
    repo = RunRepo({a: uuid4(), b: uuid4()})

    async def search(topic: str, limit: int) -> Any:
        return outcome([a, b], [])

    s = AssistantService(search, repo, Clock())
    plan = asyncio.run(s.create_plan("organize_copy", "과제"))
    run = asyncio.run(s.approve(UUID(plan["id"]), plan["plan_hash"], "바탕 화면"))
    return s, repo, [a, b], run


def test_results_only_for_plan_items_and_safe_names() -> None:
    s, _repo, (a, _b), run = run_setup()
    rid = UUID(run["run_id"])
    with pytest.raises(AssistantError) as e:
        asyncio.run(s.record_result(rid, uuid4(), "copied", "x.pdf", None, None))
    assert e.value.code == "RUN_ITEM_NOT_IN_PLAN"
    for bad in ("../x.pdf", "a\\b.pdf", "..", ""):
        with pytest.raises(AssistantError) as e2:
            asyncio.run(s.record_result(rid, a, "copied", bad, None, None))
        assert e2.value.code == "RUN_BAD_NAME"


def test_partial_then_retry_failed_completes() -> None:
    s, repo, (a, b), run = run_setup()
    rid = UUID(run["run_id"])
    asyncio.run(s.record_result(rid, a, "copied", "과제.pdf", "0" * 64, None))
    asyncio.run(s.record_result(rid, b, "failed", None, None, "NotAllowedError"))
    assert asyncio.run(s.complete_run(rid))["state"] == "partial"
    asyncio.run(s.record_result(rid, b, "copied", "과제_2.pdf", "1" * 64, None))  # 실패 항목만 다시
    assert asyncio.run(s.complete_run(rid))["state"] == "completed"
    assert repo.items[b]["status"] == "copied"
