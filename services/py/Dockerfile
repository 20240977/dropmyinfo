# DropMyInfo api·worker 공용 이미지
FROM python:3.12.15-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
# libmagic: 파일 형식 판별. postgresql-client-16: 백업(pg_dump)·복원 검증(pg_restore). 서버(16)와 같은 판이어야 해서
# 데비안 기본(15) 대신 PostgreSQL 공식 apt 저장소(PGDG)에서 받는다.
# 기반 이미지 이후 나온 보안 수정도 받는다(apt-get upgrade, Phase 43)
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends libmagic1 ca-certificates curl \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client-16 \
 && apt-get purge -y curl && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini* ./
RUN uv sync --frozen --no-dev \
 && useradd --create-home --uid 10001 dmi
ENV PATH="/app/.venv/bin:$PATH"
USER dmi
EXPOSE 8000
CMD ["dropmyinfo", "serve"]
