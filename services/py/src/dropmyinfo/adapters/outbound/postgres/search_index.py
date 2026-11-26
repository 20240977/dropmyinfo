"""검색 색인 저장 (Phase 19): chunks와 item_search_fields.

worker(동기)와 API(비동기) 양쪽에서 같은 SQL을 쓴다.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, Engine, text
from sqlalchemy.ext.asyncio import AsyncConnection

from dropmyinfo.domain.chunking import Chunk
from dropmyinfo.domain.search_text import compact, normalize, search_field_values, token_string

FIELDS_SOURCE = text(
    """
    SELECT i.display_title, v.original_name, COALESCE(v.relative_path, v.original_name) AS path,
           COALESCE((SELECT array_agg(t.name ORDER BY t.name) FROM item_tags it JOIN tags t ON t.id = it.tag_id
                     WHERE it.item_id = i.id), '{}') AS tags,
           COALESCE((SELECT body FROM user_annotations a WHERE a.item_id = i.id), '') AS notes
    FROM items i JOIN item_versions v ON v.id = i.current_version_id WHERE i.id = :id
    """
)

UPSERT_FIELDS = text(
    """
    INSERT INTO item_search_fields (item_id, title_norm, filename_norm, path_norm, tags_norm, notes_norm, tsv)
    VALUES (:id, :title_norm, :filename_norm, :path_norm, :tags_norm, :notes_norm,
            setweight(to_tsvector('simple', :tok_a), 'A') || setweight(to_tsvector('simple', :tok_b), 'B')
            || setweight(to_tsvector('simple', :tok_c), 'C'))
    ON CONFLICT (item_id) DO UPDATE SET
      title_norm = EXCLUDED.title_norm, filename_norm = EXCLUDED.filename_norm, path_norm = EXCLUDED.path_norm,
      tags_norm = EXCLUDED.tags_norm, notes_norm = EXCLUDED.notes_norm, tsv = EXCLUDED.tsv
    """
)


def _field_params(item_id: UUID, row: Any) -> dict[str, Any]:
    return {
        "id": item_id,
        **search_field_values(
            row.display_title, row.original_name, row.path, list(row.tags or []), row.notes
        ),
    }


def refresh_search_fields_sync(conn: Connection, item_id: UUID) -> None:
    row = conn.execute(FIELDS_SOURCE, {"id": item_id}).first()
    if row is not None:
        conn.execute(UPSERT_FIELDS, _field_params(item_id, row))


async def refresh_search_fields(conn: AsyncConnection, item_id: UUID) -> None:
    row = (await conn.execute(FIELDS_SOURCE, {"id": item_id})).first()
    if row is not None:
        await conn.execute(UPSERT_FIELDS, _field_params(item_id, row))


class PgSearchIndex:
    """worker용: 한 버전의 청크를 통째로 바꾸고 다른 버전 청크는 검색에서 뺀다 (멱등)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def replace_chunks(self, item_id: UUID, version_id: UUID, chunks: list[Chunk], now: datetime) -> int:
        with self._engine.begin() as conn:
            conn.execute(text("DELETE FROM chunks WHERE version_id = :v"), {"v": version_id})
            if chunks:
                conn.execute(
                    text(
                        "INSERT INTO chunks (id, item_id, version_id, block_ids, location, ordinal, heading_path, "
                        "text, text_norm, text_compact, tsv, is_current) VALUES (:id, :item, :v, :blocks, "
                        "CAST(:loc AS jsonb), :ord, :hp, :text, :norm, :compact, "
                        "to_tsvector('simple', :tokens), true)"
                    ),
                    [
                        {
                            "id": uuid4(),
                            "item": item_id,
                            "v": version_id,
                            "blocks": c.block_ids,
                            "loc": json.dumps(c.location, ensure_ascii=False),
                            "ord": c.ordinal,
                            "hp": c.heading_path,
                            "text": c.text,
                            "norm": normalize(c.text),
                            "compact": compact(c.text),
                            "tokens": token_string(f"{c.heading_path} {c.text}"),
                        }
                        for c in chunks
                    ],
                )
            conn.execute(
                text(
                    "UPDATE chunks SET is_current = false WHERE item_id = :i AND version_id <> :v AND is_current"
                ),
                {"i": item_id, "v": version_id},
            )
            refresh_search_fields_sync(conn, item_id)
            conn.execute(text("UPDATE items SET updated_at = :now WHERE id = :i"), {"i": item_id, "now": now})
        return len(chunks)


class PgEmbeddingStore:
    """worker용: 현재 청크 중 이 모델 버전 임베딩이 없는 것만 돌려주고 저장한다 (멱등·이어하기)."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def pending_chunks(self, version_id: UUID, model_version: str) -> list[tuple[UUID, str]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT c.id, c.heading_path, c.text, i.display_title FROM chunks c JOIN items i ON i.id = c.item_id
                    WHERE c.version_id = :v AND c.is_current AND NOT EXISTS (
                      SELECT 1 FROM chunk_embeddings e WHERE e.chunk_id = c.id AND e.model_version = :m)
                    ORDER BY c.ordinal
                    """
                ),
                {"v": version_id, "m": model_version},
            )
            return [
                (r.id, Chunk([], {}, r.heading_path, r.text).embedding_input(r.display_title)) for r in rows
            ]

    def save(self, model_version: str, pairs: list[tuple[UUID, list[float]]]) -> None:
        if not pairs:
            return
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO chunk_embeddings (chunk_id, model_version, embedding) "
                    "VALUES (:c, :m, CAST(:e AS vector)) ON CONFLICT (chunk_id, model_version) "
                    "DO UPDATE SET embedding = EXCLUDED.embedding"
                ),
                [
                    {"c": cid, "m": model_version, "e": "[" + ",".join(f"{x:.6f}" for x in vec) + "]"}
                    for cid, vec in pairs
                ],
            )
