FROM node:22-slim AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
ARG PYTHON_URL=http://127.0.0.1:8001
ENV PYTHON_URL=$PYTHON_URL
RUN npm run build

FROM python:3.13-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini procps \
    && rm -rf /var/lib/apt/lists/*
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY server/dashboard ./server/dashboard
COPY --from=web /build/.next/standalone ./web
COPY --from=web /build/.next/static ./web/.next/static
COPY --from=web /build/public ./web/public

RUN groupadd --gid 10001 dashboard \
    && useradd --system --uid 10001 --gid 10001 dashboard \
    && mkdir /data \
    && chown dashboard /data
USER dashboard

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH=/app/server \
    PYTHONUNBUFFERED=1
EXPOSE 3000
ENTRYPOINT ["tini", "-s", "--"]
CMD ["python", "-m", "dashboard", "launch", "--config", "/config/dashboard.yaml"]
