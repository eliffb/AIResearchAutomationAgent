# bookworm, not the moving "slim" tag: Debian 13 (trixie) no longer ships wkhtmltopdf.
FROM python:3.11-slim-bookworm

WORKDIR /app

# wkhtmltopdf is required by pdfkit for PDF report generation
RUN apt-get update \
    && apt-get install -y --no-install-recommends wkhtmltopdf curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as non-root; reports/ must be writable
RUN useradd --create-home appuser \
    && mkdir -p /app/reports \
    && chown -R appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
    CMD curl -fs http://localhost:${PORT:-8000}/health || exit 1

# ${PORT:-8000}: Railway injects PORT at runtime; the fallback keeps plain
# `docker run` / docker-compose working, where PORT is unset and a bare $PORT
# would expand to an empty string and crash uvicorn.
CMD uvicorn src.api.app:app --host 0.0.0.0 --port ${PORT:-8000}
