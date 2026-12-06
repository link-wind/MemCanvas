# Multi-stage Dockerfile: builds React 19 + Tailwind v4 Web UI and serves it via FastAPI

FROM node:22-slim AS web-builder
WORKDIR /build/apps/desktop
COPY apps/desktop/package.json apps/desktop/package-lock.json ./
RUN npm ci
COPY apps/desktop/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock README.md ./
COPY packages/ ./packages/

RUN uv sync --no-dev --no-group research --package memcanvas-server --package memcanvas-mcp

COPY --from=web-builder /build/apps/desktop/dist /app/web-dist

RUN useradd --create-home --uid 1000 memcanvas \
    && mkdir -p /data/workspace \
    && chown -R memcanvas:memcanvas /app /data

USER memcanvas

ENV MEMCANVAS_WEB_DIST=/app/web-dist
ENV PYTHONUNBUFFERED=1

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)"

CMD ["uv", "run", "--no-sync", "memcanvas-server", "--host", "0.0.0.0", "--port", "8765", "--workspace", "/data/workspace", "--seed-demo", "--web-dist", "/app/web-dist"]
