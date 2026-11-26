"""컴퓨터 비서 계획 저장소 (Phase 34, assistant_plans·assistant_runs)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from dropmyinfo.application.assistant_service import PlanRow


class PgAssistantRepository:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def current_versions(self, item_ids: list[UUID]) -> dict[UUID, UUID]:
        if not item_ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT id, current_version_id FROM items WHERE id = ANY(CAST(:ids AS uuid[])) "
                    "AND deleted_at IS NULL AND current_version_id IS NOT NULL"
                ),
                {"ids": item_ids},
            )
            return {r.id: r.current_version_id for r in rows}

    async def targets(self, item_ids: list[UUID]) -> list[dict[str, Any]]:
        if not item_ids:
            return []
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT i.id, i.display_title, i.ext, v.original_name, v.relative_path, b.size_bytes "
                    "FROM items i JOIN item_versions v ON v.id = i.current_version_id "
                    "LEFT JOIN blobs b ON b.sha256 = v.blob_sha256 WHERE i.id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": item_ids},
            )
            by_id = {
                r.id: {
                    "id": str(r.id),
                    "title": r.display_title,
                    "ext": r.ext,
                    "original_name": r.original_name,
                    "relative_path": r.relative_path or r.original_name,
                    "size_bytes": r.size_bytes or 0,
                }
                for r in rows
            }
        return [by_id[i] for i in item_ids if i in by_id]  # 검색 순서 유지

    async def insert_plan(self, plan: PlanRow) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO assistant_plans (id, intent, topic, target_item_ids, target_version_ids, plan_hash, "
                    "state, expires_at, created_at) VALUES (:id, :i, :t, :items, :vers, :h, :s, :exp, :now)"
                ),
                {
                    "id": plan.id,
                    "i": plan.intent,
                    "t": plan.topic,
                    "items": plan.item_ids,
                    "vers": plan.version_ids,
                    "h": plan.plan_hash,
                    "s": plan.state,
                    "exp": plan.expires_at,
                    "now": plan.created_at,
                },
            )

    async def get_plan(self, plan_id: UUID) -> PlanRow | None:
        async with self._engine.connect() as conn:
            r = (
                await conn.execute(text("SELECT * FROM assistant_plans WHERE id = :id"), {"id": plan_id})
            ).first()
        if r is None:
            return None
        return PlanRow(
            id=r.id,
            intent=r.intent,
            topic=r.topic,
            item_ids=list(r.target_item_ids),
            version_ids=list(r.target_version_ids),
            plan_hash=r.plan_hash,
            state=r.state,
            expires_at=r.expires_at,
            created_at=r.created_at,
        )

    async def approve(
        self,
        plan_id: UUID,
        expect_state: str,
        run_id: UUID,
        run_key: str,
        destination: str,
        folder: str,
        now: datetime,
    ) -> bool:
        """상태가 expect_state일 때만 승인으로 바꾸고 실행 기록을 만든다(한 번만, 동시 승인 방지)."""
        async with self._engine.begin() as conn:
            done = await conn.execute(
                text("UPDATE assistant_plans SET state = 'approved' WHERE id = :id AND state = :s"),
                {"id": plan_id, "s": expect_state},
            )
            if done.rowcount != 1:
                return False
            await conn.execute(
                text(
                    "INSERT INTO assistant_runs (id, plan_id, run_key, destination_label, output_folder, state, "
                    "approved_at) VALUES (:id, :p, :k, :d, :f, 'approved', :now)"
                ),
                {"id": run_id, "p": plan_id, "k": run_key, "d": destination, "f": folder, "now": now},
            )
        return True

    async def set_plan_state(self, plan_id: UUID, state: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE assistant_plans SET state = :s WHERE id = :id AND state = 'proposed'"),
                {"s": state, "id": plan_id},
            )

    async def get_run(self, run_id: UUID) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            r = (
                await conn.execute(
                    text(
                        "SELECT r.*, p.topic, p.target_item_ids FROM assistant_runs r "
                        "JOIN assistant_plans p ON p.id = r.plan_id WHERE r.id = :id"
                    ),
                    {"id": run_id},
                )
            ).first()
            if r is None:
                return None
            items = await conn.execute(
                text(
                    "SELECT item_id, status, written_name, sha256, error_code FROM assistant_run_items "
                    "WHERE run_id = :id"
                ),
                {"id": run_id},
            )
            results = [
                {
                    "item_id": str(x.item_id),
                    "status": x.status,
                    "written_name": x.written_name,
                    "sha256": x.sha256,
                    "error_code": x.error_code,
                }
                for x in items
            ]
        return {
            "id": str(r.id),
            "plan_id": str(r.plan_id),
            "run_key": r.run_key,
            "topic": r.topic,
            "destination_label": r.destination_label,
            "output_folder": r.output_folder,
            "state": r.state,
            "approved_at": r.approved_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "item_ids": [str(i) for i in r.target_item_ids],
            "results": results,
        }

    async def record_result(
        self,
        run_id: UUID,
        item_id: UUID,
        status: str,
        written_name: str | None,
        sha256: str | None,
        error: str | None,
    ) -> None:
        """파일별 결과(감사 기록). 같은 자료를 다시 보고하면(재시도) 마지막 결과로 바꾼다."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO assistant_run_items (run_id, item_id, status, written_name, sha256, error_code) "
                    "VALUES (:r, :i, :s, :n, :h, :e) ON CONFLICT (run_id, item_id) DO UPDATE SET "
                    "status = EXCLUDED.status, written_name = EXCLUDED.written_name, sha256 = EXCLUDED.sha256, "
                    "error_code = EXCLUDED.error_code"
                ),
                {"r": run_id, "i": item_id, "s": status, "n": written_name, "h": sha256, "e": error},
            )
            await conn.execute(
                text("UPDATE assistant_runs SET state = 'running' WHERE id = :r AND state = 'approved'"),
                {"r": run_id},
            )

    async def finish_run(self, run_id: UUID, state: str, now: datetime) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE assistant_runs SET state = :s, finished_at = :now WHERE id = :r"),
                {"s": state, "now": now, "r": run_id},
            )
