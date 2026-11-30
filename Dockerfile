FROM ghcr.io/astral-sh/uv:0.11.29 AS uv

FROM python:3.14-slim-bookworm
COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,id=steelvision-uv,target=/root/.cache/uv,sharing=locked \
    uv sync --locked --no-dev --no-install-project
COPY backend/ backend/
COPY line_simulator/ line_simulator/
COPY alembic.ini ./
