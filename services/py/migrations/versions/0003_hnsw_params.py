"""HNSW 인덱스 품질 상향: m=32, ef_construction=200 (설계서 11.8).

e5 벡터는 서로 다른 글도 코사인 0.75~0.85에 몰려 기본값(m=16, ef_construction=64)으로는 재현율이 떨어졌다.
같은 데이터에서 검색 품질 Recall@5: 기본 인덱스 0.82 → 이 인덱스 0.88(ef_search 100), 정확 탐색 0.92.
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET maintenance_work_mem = '1GB'")
    op.execute("DROP INDEX IF EXISTS chunk_emb_hnsw")
    op.execute(
        "CREATE INDEX chunk_emb_hnsw ON chunk_embeddings USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 32, ef_construction = 200)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS chunk_emb_hnsw")
    op.execute("CREATE INDEX chunk_emb_hnsw ON chunk_embeddings USING hnsw (embedding vector_cosine_ops)")
