# Harbor Mutual DAST lab: a deliberately vulnerable claims portal and JSON API, in one container. No LLM.
# Build context is the repository root, like the other apps (and CI's image publishing loop).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DAST_DATA=/app/data

WORKDIR /app

COPY dast-lab/requirements.txt .
RUN pip install -r requirements.txt

COPY dast-lab/dast_lab ./dast_lab

# Non-root user; dast-lab.db, documents/ and private/ live in /app/data.
RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown -R app:app /app
USER app
VOLUME ["/app/data"]

EXPOSE 8200
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8200/health', timeout=2)"

CMD ["uvicorn", "dast_lab.server:app", "--host", "0.0.0.0", "--port", "8200", "--no-server-header"]
