"""답변 상세·메모 저장 (Phase 30, FR-RAG-005~007).

answers에 질문 원문(로컬 DB에만 저장)·종류(ask|compare)·근거 카드 스냅숏·저장한 메모 id를 더한다.

Revision ID: 0004
Revises: 0003
"""

from __future__ import annotations

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE answers "
        "ADD COLUMN kind TEXT NOT NULL DEFAULT 'ask' CHECK (kind IN ('ask','compare')), "
        "ADD COLUMN question TEXT, "
        "ADD COLUMN evidence JSONB, "
        "ADD COLUMN note_item_id UUID REFERENCES items(id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE answers DROP COLUMN note_item_id, DROP COLUMN evidence, DROP COLUMN question, DROP COLUMN kind"
    )
