# Harbor Mutual script agent: one image, two roles (MCP tool server, agent service); see docker-compose.yml.
# Build context is the repository root so the shared LLM factory can be installed. No browsers, JDK or .NET: the
# agent writes and statically checks scripts; running them is the test framework's job (runners/).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    SCRIPTGEN_DB=/app/data/scriptgen.db \
    SCRIPTGEN_OUT=/app/data/out

WORKDIR /app

COPY common/harbor_llm /opt/harbor_llm
RUN pip install "/opt/harbor_llm[all]"
# the agent registry library: card, episode stores (pip extra [redis] for a Redis store)
COPY common/harbor_agents /opt/harbor_agents
RUN pip install "/opt/harbor_agents[redis]"

COPY scriptgen-agent/requirements.txt .
RUN pip install -r requirements.txt

COPY scriptgen-agent/scriptgen_agent ./scriptgen_agent

RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown -R app:app /app
USER app

EXPOSE 8800 9800
CMD ["uvicorn", "scriptgen_agent.service:app", "--host", "0.0.0.0", "--port", "8800"]
