# syntax=docker/dockerfile:1
# Free hosting with one service: FastAPI serves the web app, runs the worker and migrates the database at start.
# Run one copy only. Build from the repository root: docker build -f infra/docker/single.Dockerfile .
FROM node:22-alpine AS web
WORKDIR /srv
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend .
RUN npm run build

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.10.6 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
WORKDIR /srv
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev
COPY backend/alembic.ini ./
COPY backend/migrations migrations
COPY backend/app app
RUN python -m compileall -q --invalidation-mode unchecked-hash app migrations

FROM python:3.12-slim
RUN python -m pip uninstall --yes --root-user-action=ignore pip
WORKDIR /srv
COPY --from=build /srv /srv
COPY --from=web /srv/dist /srv/web
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    STATIC_DIR=/srv/web WORKER_EMBEDDED=true PORT=8000
# Shown in the metrics. Last, so a new version does not rebuild the layers above.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health/live', timeout=3)"]
# The host chooses PORT.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --no-server-header --timeout-graceful-shutdown 20"]
