# CivicStein API image (alternative to the native Render runtime in render.yaml). No secrets are baked in.
# Build from the REPOSITORY ROOT so the runtime knowledge files are available:
#   docker build -f backend/Dockerfile -t civicstein-api .
# Only knowledge/sources.json and knowledge/graph/ are copied; restricted source documents are never included.
FROM python:3.11.9-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    KNOWLEDGE_DIR=/app/knowledge EMBEDDING_CACHE_DIR=/app/.cache/fastembed
WORKDIR /app
RUN useradd --create-home --uid 10001 civicstein
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY --chown=civicstein:civicstein backend/ .
COPY --chown=civicstein:civicstein knowledge/sources.json knowledge/sources.json
COPY --chown=civicstein:civicstein knowledge/graph/ knowledge/graph/
USER civicstein
# Bake the embedding model into the image so cold starts do not download it.
RUN python -m scripts.prefetch_embedding_model
EXPOSE 8000
# One process (one embedding model in memory). --proxy-headers makes rate limiting see the client IP.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
