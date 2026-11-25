"""실제 PostgreSQL(pgvector) 컨테이너를 쓰는 컴포넌트 테스트 공용 픽스처."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

PG_IMAGE = "pgvector/pgvector:0.8.0-pg16"


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """DMI_TEST_DATABASE_URL이 있으면 그 DB를, 없으면 testcontainers로 새 DB를 쓴다."""
    existing = os.environ.get("DMI_TEST_DATABASE_URL")
    if existing:
        yield existing
        return
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer(PG_IMAGE, driver="asyncpg") as pg:
        yield pg.get_connection_url()
