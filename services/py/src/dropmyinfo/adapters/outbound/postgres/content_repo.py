"""정규화 결과 저장소 (worker 동기): content_blocks, 로컬 요약, 민감도."""

from __future__ import annotations

import json
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Engine, text

from dropmyinfo.domain.document import Block


class PgContentRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def replace_blocks(
        self,
        item_id: UUID,
        version_id: UUID,
        processor_version: str,
        blocks: list[Block],
        summary: str,
        sensitive: bool,
        now: datetime,
        title: str | None = None,
    ) -> list[UUID]:
        """같은 버전의 블록을 통째로 바꾼다 (재처리 멱등). 사용자가 허용한 민감도는 덮어쓰지 않는다."""
        ids = [uuid4() for _ in blocks]
        with self._engine.begin() as conn:
            conn.execute(text("DELETE FROM content_blocks WHERE version_id = :v"), {"v": version_id})
            if blocks:
                conn.execute(
                    text(
                        "INSERT INTO content_blocks (id, version_id, processor_version, ordinal, block_type, "
                        "location, text, extra) VALUES (:id, :v, :pv, :o, :t, CAST(:loc AS jsonb), :txt, "
                        "CAST(:extra AS jsonb))"
                    ),
                    [
                        {
                            "id": bid,
                            "v": version_id,
                            "pv": processor_version,
                            "o": i,
                            "t": b.block_type,
                            "loc": json.dumps(b.location, ensure_ascii=False),
                            "txt": b.text,
                            "extra": json.dumps(b.extra, ensure_ascii=False) if b.extra else None,
                        }
                        for i, (bid, b) in enumerate(zip(ids, blocks, strict=True))
                    ],
                )
            conn.execute(
                text(
                    """
                    UPDATE items SET local_summary = :s, updated_at = :now, system_title = COALESCE(:title, system_title),
                      sensitivity = CASE WHEN sensitivity = 'user_allowed' THEN sensitivity
                                         WHEN :sens THEN 'sensitive' ELSE 'none' END
                    WHERE id = :id
                    """
                ),
                {"id": item_id, "s": summary, "sens": sensitive, "now": now, "title": title},
            )
        return ids

    def load_blocks(self, version_id: UUID) -> list[tuple[UUID, Block]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, block_type, text, location, extra FROM content_blocks WHERE version_id = :v "
                    "ORDER BY ordinal"
                ),
                {"v": version_id},
            )
            return [
                (r.id, Block(r.block_type, r.text, dict(r.location), dict(r.extra) if r.extra else None))
                for r in rows
            ]
