# One-shot seeder for the demo company databases (all data FICTIONAL).
# The dataset is generated at image build time (deterministic for a given SEED),
# so `target-seed` only has to load it.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.33 /uv /uvx /bin/

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev

ARG SEED=42
RUN python -m mizan_synth build --seed "${SEED}" --out /app/output

USER nobody
ENTRYPOINT ["python", "-m", "mizan_synth"]
CMD ["seed", "--dsn", "host=target-db port=5432 user=postgres dbname=postgres", "--out", "/app/output"]
