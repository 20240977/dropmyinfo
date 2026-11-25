# DropMyInfo api·worker 공용 이미지
FROM python:3.12.8-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN apt-get update \
 && apt-get install -y --no-install-recommends libmagic1 \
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
