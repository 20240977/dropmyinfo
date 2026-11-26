"""주제·개체 노드 이름 (Phase 33, 구현설계서 14.4).

relations의 HAS_TOPIC·MENTIONS 도착 노드(주제·개체)는 자료가 아니라서 이름을 따로 둔다. id는 정규화한 이름에서
결정적으로 만든다(domain/relations.py). 관계를 빠르게 찾도록 도착 쪽 색인도 더한다.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE graph_entities ("
        "  id UUID PRIMARY KEY,"
        "  kind TEXT NOT NULL CHECK (kind IN ('topic','person','org','place','project','course')),"
        "  name TEXT NOT NULL,"
        "  created_at TIMESTAMPTZ NOT NULL"
        ")"
    )
    op.execute("CREATE INDEX relations_target ON relations (target_id, type)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS relations_target")
    op.execute("DROP TABLE graph_entities")
