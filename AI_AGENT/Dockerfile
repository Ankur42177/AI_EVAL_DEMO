# Python agent service (FastAPI + LangGraph). Multi-stage: build with uv, run without it.
#   docker build -t kev-agent AI_AGENT && docker run -p 8000:8000 -e AGENT_MODEL=fake kev-agent
#
# GOTCHA: db.py finds data/ relative to its own file (PROJECT_ROOT = parents[2]). That only
# works with the project installed EDITABLE (uv sync's default: .venv points at /app/src).
# A --no-editable install moves db.py into site-packages and the snapshot is not found.

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
# Dependencies first: this layer is cached until uv.lock changes.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY data/kev_2026.12.09.json data/SNAPSHOT.md ./data/
RUN uv sync --frozen --no-dev \
 && .venv/bin/python -m kev_analyst.db          # bake the read-only SQLite DB into the image

FROM python:3.12-slim
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app:app /app /app
USER app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    AGENT_MODEL=fake
EXPOSE 8000
# Render (and most PaaS) inject $PORT; locally it defaults to 8000.
CMD ["sh", "-c", "exec uvicorn kev_analyst.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
