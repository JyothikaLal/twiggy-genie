FROM node:22-bookworm-slim AS web
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci --ignore-scripts --include=optional --include=dev
RUN node -e "const e = require('esbuild'); e.transformSync('const x = 1'); console.log('esbuild verification: PASS', e.version)"
COPY frontend/ ./
RUN npm test && npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/twiggy
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home twiggy
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY data ./data
COPY scripts ./scripts
COPY --from=web /build/frontend/dist ./frontend/dist
COPY deploy/start.sh ./deploy/start.sh
RUN chmod -R a+rX,go-w /srv/twiggy
USER twiggy
EXPOSE 8000
CMD ["sh", "deploy/start.sh"]
