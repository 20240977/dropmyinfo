"""삭제함 자료의 청크를 검색 색인에서 뺀다 (Phase 48).

chunks의 검색 색인(tsv·trigram GIN, item 색인)은 `WHERE is_current` 부분 색인이다. 지금까지는 삭제함으로 옮겨도
청크가 그대로 남아, 큰 자료를 삭제함에 넣으면 검색이 그 청크를 하나하나 걸러 내느라 수십 초 걸렸다.
이제 삭제·복원 때 is_current를 맞춘다(item_edits.set_deleted). 이미 삭제함에 있는 자료도 한 번 맞춘다.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE chunks c SET is_current = false FROM items i "
        "WHERE i.id = c.item_id AND i.deleted_at IS NOT NULL AND c.is_current"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE chunks c SET is_current = true FROM items i "
        "WHERE i.id = c.item_id AND i.deleted_at IS NOT NULL AND c.version_id = i.current_version_id"
    )
