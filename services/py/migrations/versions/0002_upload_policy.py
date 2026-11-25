"""업로드 중복 처리 방식과 완료 결과(멱등 응답) 열 추가

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE uploads ADD COLUMN duplicate_policy TEXT NOT NULL DEFAULT 'add_source'")
    op.execute("ALTER TABLE uploads ADD COLUMN result JSONB")
    op.execute("CREATE INDEX item_versions_blob ON item_versions (blob_sha256)")
    op.execute("CREATE INDEX uploads_expires ON uploads (expires_at) WHERE state = 'open'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uploads_expires")
    op.execute("DROP INDEX IF EXISTS item_versions_blob")
    op.execute("ALTER TABLE uploads DROP COLUMN IF EXISTS result")
    op.execute("ALTER TABLE uploads DROP COLUMN IF EXISTS duplicate_policy")
