# Single-container build: the FastAPI backend also serves the built React app (one origin, no CORS, one thing to deploy).

# ---- 1. build the frontend ----
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. runtime ----
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/opt/hf
WORKDIR /app/backend

# CPU-only PyTorch (the default wheel bundles CUDA and adds gigabytes the CPU embedder never uses).
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch
COPY backend/requirements.txt backend/constraints.txt ./
RUN pip install -r requirements.txt

# Bake the embedding model into the image so the first request is not a download.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

COPY backend/ ./
COPY sample_docs/ /app/sample_docs/
COPY --from=frontend /app/frontend/dist /app/frontend/dist

RUN useradd --create-home --uid 1000 verity && mkdir -p /data && chown -R verity /data /app "$HF_HOME" && chmod -R u+rX "$HF_HOME"
USER verity
# Fail the build if the runtime user cannot load the baked weights without the network.
RUN --network=none python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

ENV ENV=production \
    FRONTEND_DIST=/app/frontend/dist \
    DATABASE_URL=sqlite:////data/verity.db \
    CHROMA_PATH=/data/chroma \
    SAMPLE_DOCS_DIR=/app/sample_docs \
    PORT=8000
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8000'), timeout=4)"

# JWT_SECRET (32+ chars), BOOTSTRAP_ADMIN_* and an LLM key must be provided at run time; they are deliberately not baked in.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
