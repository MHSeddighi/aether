FROM python:3.12-slim AS base

# The docker CLI ships in the image so the build worker (which shares the host's Docker socket) can
# run `docker build`/`docker run` for bot images; the api/agent worker never needs it but the shared
# image keeps one build (Rule 3). On Debian 13 the CLI lives in its own `docker-cli` package —
# `docker.io` would also pull the daemon, which this client-only image does not want.
RUN apt-get update \
    && apt-get install -y --no-install-recommends docker-cli \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependencies first so the layer caches across code edits.
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.11.30 \
    && uv sync --frozen --no-install-project --no-dev

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

ENV PATH="/app/.venv/bin:$PATH" \
    DATA_DIR=/data
RUN mkdir -p /data

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
