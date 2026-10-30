# syntax=docker/dockerfile:1.7
# Build context: services/api

FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm AS runtime
# OCR for scanned pages is optional; build with --build-arg WITH_OCR=true to include it.
ARG WITH_OCR=false
RUN if [ "$WITH_OCR" = "true" ]; then \
      apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
      && rm -rf /var/lib/apt/lists/*; \
    fi
RUN useradd --create-home --uid 10001 finura \
    && mkdir -p /app/storage/documents && chown -R finura:finura /app/storage
WORKDIR /app
COPY --from=build --chown=finura:finura /app /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    FINURA_DOCUMENT_STORAGE_DIR=/app/storage/documents
USER finura
EXPOSE 8000
# Apply migrations, load verified reference data, fail ingestion jobs a previous
# container left unfinished, then serve. One process runs background jobs.
CMD ["sh", "-c", "alembic upgrade head && python -m finura.cli seed && python -m finura.cli recover-jobs && uvicorn finura.main:create_app --factory --host 0.0.0.0 --port 8000"]
