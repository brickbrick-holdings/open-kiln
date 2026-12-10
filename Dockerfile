# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS web
WORKDIR /src
RUN npm install --global pnpm@11.25.0
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps/web/package.json apps/web/package.json
COPY apps/desktop/package.json apps/desktop/package.json
COPY packages/sdk/package.json packages/sdk/package.json
RUN pnpm install --frozen-lockfile
COPY apps/web apps/web
COPY tokens.css ./tokens.css
RUN pnpm --filter @open-kiln/web build

FROM python:3.13-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPEN_KILN_CLOUD=1 OPEN_KILN_DATA_DIR=/data OPEN_KILN_WEB_DIR=/app/web
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 && rm -rf /var/lib/apt/lists/*
COPY packages/engine /app/engine
COPY docs/wiki /app/engine/src/open_kiln/wiki
COPY requirements-engine.lock /app/requirements-engine.lock
RUN pip install --no-cache-dir -c /app/requirements-engine.lock /app/engine && useradd --uid 10001 --create-home kiln && mkdir /data && chown kiln:kiln /data
COPY --from=web /src/apps/web/dist /app/web
COPY examples /app/examples
COPY scripts/docker_entry.py /app/docker_entry.py
USER kiln
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 CMD python -c "import os,urllib.request; r=urllib.request.Request('http://127.0.0.1:8000/api/v1/workspaces',headers={'Authorization':'Bearer '+os.environ['OPEN_KILN_TOKEN']}); urllib.request.urlopen(r,timeout=3).close()"
ENTRYPOINT ["python", "/app/docker_entry.py"]
