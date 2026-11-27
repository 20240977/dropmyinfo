"""pgvector 확장 갱신 (Phase 43).

보안 수정 때문에 DB 이미지를 pgvector 0.8.0에서 0.8.6으로 올렸다. 확장 공유 라이브러리는 이미지와 함께 바뀌지만
DB 안의 확장 정의는 ALTER EXTENSION을 해야 따라온다. 같은 판이면 아무 일도 하지 않는다.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER EXTENSION vector UPDATE")


def downgrade() -> None:
    # 확장 정의를 내리면 0.8.6 이미지와 맞지 않는다. 되돌리지 않는다.
    pass
