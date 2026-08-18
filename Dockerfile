# ═══════════════════════════════════════════════════════
#  PearlCare — Production Dockerfile
#  Multi-stage: builder → production
#  Runtime: Python 3.12-slim + Gunicorn + Uvicorn workers
# ═══════════════════════════════════════════════════════

# ── Stage 1: Builder ─────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/build/deps -r requirements.txt


# ── Stage 2: Production Runtime ──────────────────────
FROM python:3.12-slim AS production

LABEL maintainer="PearlCare Dental Clinic"
LABEL description="Production — FastAPI + Gunicorn + Uvicorn workers"
LABEL version="2.0.0"

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl && rm -rf /var/lib/apt/lists/*

RUN groupadd --system appgroup && \
    useradd --system --gid appgroup --shell /bin/false --home /app appuser

WORKDIR /app

COPY --from=builder /build/deps /usr/local

COPY --chown=appuser:appgroup main.py          ./main.py
COPY --chown=appuser:appgroup gunicorn.conf.py ./gunicorn.conf.py
COPY --chown=appuser:appgroup templates/       ./templates/
COPY --chown=appuser:appgroup static/          ./static/

RUN mkdir -p /app/data /app/logs && \
    chown -R appuser:appgroup /app/data /app/logs && \
    echo '{"patients":[],"appointments":[],"treatments":[],"activity":[]}' \
    > /app/db.json && chown appuser:appgroup /app/db.json

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    APP_ENV=production \
    PORT=8000 \
    WORKERS=4 \
    LOG_LEVEL=info \
    DB_PATH=/app/db.json

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD curl -f http://localhost:8000/api/stats || exit 1

CMD ["python3", "-m", "gunicorn", "main:app", "--config", "gunicorn.conf.py"]
