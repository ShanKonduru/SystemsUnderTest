# Agent registry: design and build plan

Status: in progress (started 2026-12-09). The agent SOP is in [agent-sop.md](agent-sop.md).

## Goal

One place to find, describe and reach every LLM agent in this repository (claims, expense, scriptgen, member desk,
chat assistant), and a factory that builds any of them in-process. Nothing that TruAssure relies on may change:
each app's endpoints, ports, images, tool names, seed data and planted defects stay as they are. Everything below is
additive, and every new behaviour is off or identical by default.

## Parts

| Part | Where | What |
|---|---|---|
| SOP | `docs/agent-sop.md` | The rules an agent declares it follows (identity, principal from host, least privilege, guarded writes, bounded runs, accounts, control endpoints, reproducibility, secrets, scaling) |
| Library | `common/harbor_agents` | `AgentSpec`, `AgentRegistry` (entry-point discovery, group `harbor.agents`), `create()` factory, agent cards, episode stores, single-writer lock, conformance checks |
| Agent cards | each agent app | `GET /.well-known/agent-card.json`, built from the app's `AgentSpec` |
| Registry service | `agent-registry/` (port 8900) | Reads every agent's card and health on a timer (pull, no self-registration); `GET /agents`, `GET /agents/{name}`, gateway `POST /agents/{name}/events` (token-protected, passes `X-Principal` through) |
| Deployment | `deploy/` | One Compose project that `include`s the apps' own compose files unchanged, plus the registry; an observed variant |

## Agent cards

Cards borrow the A2A AgentCard fields (name, description, version, provider, capabilities, default modes, skills)
so A2A-aware tools can read them. The agents are **not** A2A protocol endpoints: their interface is this repo's
own (`POST /events` with `X-Principal`, or the chat UI). That interface, the declared SOP controls and the scaling
facts travel in one card extension, `capabilities.extensions[0]`, with URI
`https://github.com/ShanKonduru/SystemsUnderTest/blob/main/docs/agent-sop.md#v1`.

## Scaling fixes (so agents can sit behind a load balancer)

| Problem | Fix | Default |
|---|---|---|
| Episodes live in process memory (`GET /episodes/{id}` misses on another replica) | Episode store chosen by `<APP>_EPISODE_STORE`: empty = in memory (as today), `sqlite:///path` (replicas on one host), `redis://...` (replicas anywhere; optional `redis` extra) | in memory, same limit (500) |
| Tool servers own a SQLite system of record | Single writer: the tool server takes an exclusive lock beside its database and refuses to start if another holds it; cards declare `tools: single`; scale the agent tier only | lock on |
| Desk signing key generated per container when `DESK_SIGNING_KEY` is unset | Create the key file atomically (first writer wins, others read it); cards list `DESK_SIGNING_KEY` as a secret replicas must share | unchanged when the variable is set |
| Sandbox reset reaches one replica | Resolved by the shared episode store (reset clears it) and the single tool database | — |
| Chat approvals wait on one websocket | Card declares `session_affinity: websocket`: the load balancer must keep a connection on one replica | — |

## Build order and status

1. [x] `docs/agent-sop.md`, this plan
2. [x] `common/harbor_agents` with tests (95 % branch coverage, ruff, mypy strict; CI job `sut-agent-registry-lib`)
3. [x] Agents: spec + card route + episode store + single-writer lock (claims, expense, scriptgen, desk, chat),
       Dockerfiles copy the library, expense wheel bundles it (and declares the `harbor.agents` entry point), CI
       installs it. Where the agents differ:
       - claims continues a caller's `traceparent` and puts token usage on its spans; expense, scriptgen, desk and
         chat export no OTel (`otel: false`), so the gateway span is their only telemetry.
       - desk's card is `kind: chat`: its entry is `POST /requests` with `{"message": ...}`, not an event, so the
         gateway does not forward to it. Triage gained token-guarded `/sandbox/status|reset` (episodes only).
       - chat declares `agent: single`: its web tier writes its own SQLite store, and pending write approvals live
         on the websocket. Only its HTTP MCP server takes the single-writer lock (stdio tools run per session).
4. [x] `agent-registry/` service, Dockerfile, compose, CI job `sut-agent-registry`, published image
       `harbor-agent-registry`
5. [~] `deploy/docker-compose.yml` and `deploy/docker-compose.observed.yml` (CI checks both resolve); a live
       whole-stack smoke test (bring the stack up offline, call every agent through the gateway) is still to do,
       as is the optional OTel Collector with spanmetrics
6. [x] README / CLAUDE.md
