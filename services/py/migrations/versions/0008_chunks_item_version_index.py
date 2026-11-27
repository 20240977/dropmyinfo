"""청크 전체 색인: item_id·version_id (Phase 48).

기존 `chunks_item`은 `WHERE is_current` 부분 색인이라, 삭제함 이동·복원(옛 버전·삭제함 청크까지 다룸)이나
버전 단위 조회가 청크 표 전체를 읽었다(13만 행에서 6.4초). 현재가 아닌 청크도 찾을 수 있게 전체 색인을 둔다.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS chunks_item_all ON chunks (item_id)")
    op.execute("CREATE INDEX IF NOT EXISTS chunks_version ON chunks (version_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS chunks_version")
    op.execute("DROP INDEX IF EXISTS chunks_item_all")
