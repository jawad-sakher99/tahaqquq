# syntax=docker/dockerfile:1
# Build: docker build -f infra/backup/Dockerfile --build-context scripts=infra/backup backend
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.10.6 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev
COPY app app

FROM python:3.12-slim
# The same major version as the server: a dump from a newer pg_dump may not restore into an older server.
ARG POSTGRES_MAJOR=16
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-common ca-certificates \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install -y --no-install-recommends "postgresql-client-$POSTGRES_MAJOR" \
    && rm -rf /var/lib/apt/lists/* /etc/ssl/private/ssl-cert-snakeoil.key /etc/ssl/certs/ssl-cert-snakeoil.pem \
    && python -m pip uninstall --yes --root-user-action=ignore pip \
    && install -d -o 10001 -g 10001 -m 700 /backups
COPY --from=build /srv /srv
COPY --from=scripts --chmod=755 backup.sh restore-check.sh schedule.sh /usr/local/bin/
WORKDIR /srv
# PYTHONPATH: the scripts can start in any folder.
ENV PATH="/srv/.venv/bin:$PATH" PYTHONPATH=/srv PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BACKUP_DIR=/backups
USER 10001:10001
VOLUME /backups
# Unhealthy when the newest backup is more than 26 hours old.
HEALTHCHECK --interval=10m --timeout=10s --start-period=15m --retries=1 \
    CMD find /backups -maxdepth 1 -name '2*Z' -mmin -1560 | grep -q .
CMD ["schedule.sh"]
