# syntax=docker/dockerfile:1
# One image for the API (default command), the worker (`python -m app.jobs`) and migrations (`alembic upgrade head`).
# Build: docker build -f infra/docker/backend.prod.Dockerfile backend
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.10.6 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev
COPY alembic.ini ./
COPY migrations migrations
COPY app app
RUN python -m compileall -q --invalidation-mode unchecked-hash app migrations

FROM python:3.12-slim
# Nothing is installed at run time.
RUN python -m pip uninstall --yes --root-user-action=ignore pip
WORKDIR /srv
COPY --from=build /srv /srv
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# Shown in the metrics. Last, so a new version does not rebuild the layers above.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION
# A number, so Kubernetes can check runAsNonRoot. Only /tmp has to be writable.
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health/live', timeout=3)"]
# WebSockets stay open for hours, so a shutdown stops waiting for them after 20 seconds.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--timeout-graceful-shutdown", "20"]
