FROM python:3.13.5-slim-bookworm@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY backend/requirements-runtime.lock /tmp/requirements.lock
RUN python -m pip install --no-cache-dir "pip==26.3" \
 && python -m pip install --no-cache-dir --requirement /tmp/requirements.lock

COPY pyproject.toml alembic.ini ./
COPY backend ./backend
RUN useradd --create-home --uid 10001 arr && chown -R arr:arr /app
USER 10001:10001

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
