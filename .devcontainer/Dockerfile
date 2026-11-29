FROM ghcr.io/astral-sh/uv:0.13.10 AS uv
FROM node:26-trixie-slim AS node

FROM python:3.13-slim-trixie

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git libatomic1 postgresql-client \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /uvx /usr/local/bin/
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && npm install -g pnpm@12.23.0 \
    && pip install --no-cache-dir rust-just==1.59.0

# Same UID as the host user, so files written to the bind mount stay editable
ARG UID=1000
RUN useradd --uid "${UID}" --create-home --shell /bin/bash dev \
    && mkdir -p /opt/venv /home/dev/.cache /workspace/web/node_modules \
    && chown -R dev:dev /opt/venv /home/dev/.cache /workspace

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PNPM_CONFIG_STORE_DIR=/home/dev/.cache/pnpm-store \
    IN_DEV=1 \
    PATH="/opt/venv/bin:${PATH}"

USER dev
WORKDIR /workspace
