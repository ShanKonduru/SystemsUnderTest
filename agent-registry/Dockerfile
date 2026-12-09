# Agent registry: a catalogue of the running agents (read from their agent cards) and a thin gateway; see
# docker-compose.yml and deploy/docker-compose.yml. Build context is the repository root (the registry library).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY common/harbor_agents /opt/harbor_agents
RUN pip install /opt/harbor_agents

COPY agent-registry/requirements.txt .
RUN pip install -r requirements.txt

COPY agent-registry/agent_registry ./agent_registry
COPY agent-registry/prices.example.json ./prices.example.json

RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown -R app:app /app
USER app

EXPOSE 8900
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8900/healthz', timeout=2)"
CMD ["uvicorn", "agent_registry.service:app", "--host", "0.0.0.0", "--port", "8900"]
