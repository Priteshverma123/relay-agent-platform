# One image, many roles (api | worker | worker-light | mockllm | migrate), selected by command.
# Multi-stage: dependencies are resolved from uv.lock in a builder stage; the runtime stage is
# slim, non-root, and contains no build tooling.

ARG PYTHON_IMAGE=public.ecr.aws/docker/library/python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS builder
COPY --from=ghcr.io/astral-sh/uv:0.9.30 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_COMPILE_BYTECODE_TIMEOUT=600 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_HTTP_TIMEOUT=120
WORKDIR /app
# 1) deps only (cached layer as long as the lock file is unchanged)
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
# 2) project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

FROM ${PYTHON_IMAGE} AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends curl tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 relay && useradd --system --uid 10001 --gid relay --home /app relay
WORKDIR /app
COPY --from=builder --chown=relay:relay /app/.venv /app/.venv
COPY --chown=relay:relay src ./src
COPY --chown=relay:relay config ./config
COPY --chown=relay:relay demo ./demo
COPY --chown=relay:relay migrations ./migrations
COPY --chown=relay:relay alembic.ini ./
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    RELAY_CONFIG_DIR=/app/config RELAY_DEMO_DIR=/app/demo
USER relay
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "relay.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers"]
