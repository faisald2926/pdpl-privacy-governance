# syntax=docker/dockerfile:1
# Athar backend image (internal code name: mizan): the same image runs the API (`api`) and the worker (`worker`).

FROM ghcr.io/astral-sh/uv:0.11.33 AS uv

FROM python:3.13-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
COPY alembic.ini docker-entrypoint.sh ./
COPY app ./app
RUN chmod 0755 docker-entrypoint.sh

FROM python:3.13-slim AS runtime
RUN groupadd --system --gid 10001 mizan \
    && useradd --system --uid 10001 --gid mizan --home-dir /app --shell /usr/sbin/nologin mizan
WORKDIR /app
COPY --from=build /app /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER mizan
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD ["python", "-m", "app.healthcheck"]
ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["api"]
