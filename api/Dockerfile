FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.13-slim-trixie

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app

# Dependencies first, so source edits do not invalidate this layer
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY alembic.ini ./
COPY migrations ./migrations
COPY sql ./sql
COPY src ./src
RUN uv sync --locked --no-dev \
    && useradd --create-home app

USER app
EXPOSE 8000
# JSON lines, and the middleware logs each request instead of the access log
CMD ["uvicorn", "journey_api.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--log-config", "src/journey_api/log_config.json", "--no-access-log"]
