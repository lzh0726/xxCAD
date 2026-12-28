FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/tsconfig*.json frontend/vite.config.ts frontend/index.html ./
COPY frontend/src/ ./src/
COPY frontend/public/ ./public/
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/requirements.txt ./backend/
RUN python -m pip install --no-cache-dir -r backend/requirements.txt \
    && useradd --system --uid 10001 --no-create-home cad \
    && install -d -o cad /app/storage
COPY backend/*.py ./backend/
COPY ops/backup.py ops/monitor.py ./ops/
COPY --from=ui /ui/dist/ ./frontend/dist/
USER cad
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8765", "--no-access-log", "--no-proxy-headers", "--timeout-graceful-shutdown", "5"]
