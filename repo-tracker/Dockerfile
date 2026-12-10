# Repo tracker: mirrors the repositories in TRACKER_REPOS, polls GitHub, keeps the event log, code graph and vectors
# in PostgreSQL (migrated with Alembic on start), and serves them; see docker-compose.yml. Build context is the
# repository root (the registry library, for the single-writer lock).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TRACKER_DATA=/app/data

# safe.directory: working copies mounted read-only from the host (clone: repositories) belong to another user
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'

WORKDIR /app

COPY common/harbor_llm /opt/harbor_llm
RUN pip install "/opt/harbor_llm[all]"

COPY common/harbor_agents /opt/harbor_agents
RUN pip install /opt/harbor_agents

COPY repo-tracker/requirements.txt .
RUN pip install -r requirements.txt

COPY repo-tracker/repo_tracker ./repo_tracker
COPY repo-tracker/alembic.ini ./alembic.ini

RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown -R app:app /app
USER app

EXPOSE 8950 9950
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8950/healthz', timeout=2)"
CMD ["python", "-m", "repo_tracker", "serve", "--host", "0.0.0.0", "--port", "8950"]
