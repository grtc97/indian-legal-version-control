# ---- Stage 1: build the React frontend ----
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Stage 2: Python API serving the built frontend ----
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
WORKDIR /app
COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY data/ data/
# data/ includes seed_cache/ (sample results pre-computed with live Gemini), so the demo is instant after a deploy
COPY samples/ samples/
COPY --from=web /web/dist frontend/dist
RUN useradd --uid 1000 --create-home lexdiff && mkdir -p /app/.cache && chown -R lexdiff /app/.cache
USER lexdiff
WORKDIR /app/backend
CMD exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
