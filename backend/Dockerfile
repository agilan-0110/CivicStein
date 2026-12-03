# CivicStein API. No secrets are baked into the image; Render injects them.
FROM python:3.11.9-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN useradd --create-home --uid 10001 civicstein
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY --chown=civicstein:civicstein . .

USER civicstein
EXPOSE 8000
# --proxy-headers makes rate limiting see the client IP behind Render's proxy.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]