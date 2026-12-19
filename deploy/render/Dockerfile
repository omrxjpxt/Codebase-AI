# Build from the repository root with the adjacent Dockerfile.dockerignore.
FROM node:22-bookworm-slim AS web
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_API_URL=/api
COPY package.json package-lock.json ./
RUN npm ci --include=dev --no-audit --no-fund
COPY next.config.ts postcss.config.js tailwind.config.ts tsconfig.json .eslintrc.json ./
COPY app ./app
COPY components ./components
COPY lib ./lib
RUN npm run build

FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NODE_PATH=/srv/node_modules
RUN apt-get update && apt-get install -y --no-install-recommends bash ca-certificates libstdc++6 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --create-home --uid 10001 codebase
WORKDIR /srv/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=web /web/node_modules/typescript /srv/node_modules/typescript
COPY --from=web /web/.next/standalone /srv/web
COPY --from=web /web/.next/static /srv/web/.next/static
COPY backend/app ./app
COPY deploy/render/start.sh /srv/start.sh
RUN mkdir -p uploads /srv/web/.next/cache && chown codebase uploads /srv/web/.next/cache
USER codebase
EXPOSE 10000
CMD ["bash", "/srv/start.sh"]
