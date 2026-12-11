# One container serves the API and the React UI. Build context = the repository root.

# --- 1. build the UI -------------------------------------------------------------
FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- 2. the backend ---------------------------------------------------------------
FROM python:3.12-slim
# git is needed for the code scan (it clones the public repository you give it)
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/ ./
# the app looks for the UI at ../frontend/dist
COPY --from=ui /ui/dist /app/frontend/dist

# Database, evidence and reports live here. Mount a volume at /data or they vanish on redeploy.
ENV QA_DATA_DIR=/data \
    PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
CMD ["sh", "-c", "uvicorn qa_agent.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
