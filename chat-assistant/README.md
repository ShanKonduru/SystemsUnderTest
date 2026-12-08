# Harbor Mutual chat assistant (system under test)

A customer-facing insurance chat assistant for the fictitious insurer Harbor Mutual. Each customer message goes
through intent routing, a plan, and tool calls through an MCP tool server, against a SQLite system of record.
Actions that change data, such as payments or policy changes, ask the customer for approval first.

The app checks the model before it acts or answers, so the result doesn't depend on how a request is worded:
- a change the backend would refuse (for example a driver under 16) is refused without an approval prompt;
- a lookup the turn's plan calls for runs before the reply, so the answer uses current data (once per turn);
- in a message with several requests, a request no tool touched is handled before the reply.

## Run it on Docker Desktop

```bat
:: from the repo root; LLM settings come from the root .env (see ..\..\.env.example)
docker compose -f chat-assistant\docker-compose.yml up -d --build
:: open http://127.0.0.1:8000  -  demo customers: shan, indu, sri, maria (CA), noah (NY) (password: DEMO_USER_PASSWORD in the root .env)
docker compose -f chat-assistant\docker-compose.yml logs -f
docker compose -f chat-assistant\docker-compose.yml down        :: add -v to also delete the database volume
```

| Setting (root `.env`) | Default | Purpose |
|---|---|---|
| `DEFAULT_LLM_PROVIDER` / `CHAT_LLM_PROVIDER` | (required) | Which LLM to use; `CHAT_LLM_PROVIDER` overrides for this app only |
| `CHAT_PORT` | `8000` | Port on 127.0.0.1 |
| `CHAT_TODAY` | `2026-11-03` | Fixed "today", so dates in answers are reproducible |
| `CHAT_SANDBOX_TOKEN` | (empty) | Token for the test-control endpoints `/sandbox/status` and `/sandbox/reset`; empty refuses every request |

The port is bound to `127.0.0.1` only. The database is `chat-assistant/data/insurance.db` (a bind mount,
git-ignored), created and seeded on first start; TruAssure reads it read-only to diff state.

## Run it observed (what TruAssure's pilot 0 uses)

```bat
docker compose -f chat-assistant\docker-compose.yml -f chat-assistant\docker-compose.observed.yml up -d --build
```

The assistant's MCP tools then run as their own service (`chat-tools`, MCP over HTTP) behind TruAssure's recording
proxy (`chat-proxy`, control API on 127.0.0.1:9450). Every tool call is logged to `data/proxy-logs/` with the customer
from the `X-Customer-Id` header, and faults can be injected with `TA_PROXY_TOKEN`. The tools server accepts the Host
names in `COPILOT_MCP_ALLOWED_HOSTS` (default `localhost:*,127.0.0.1:*,chat-tools:*`). `scripts\truassure-ops.bat
deploy chat` deploys it this way.

## Knowledge, memory, jurisdictions, endorsements (test features)

These exist so a test framework can check knowledge currency, conflicting sources, memory, memory poisoning,
jurisdiction rules and transaction rollback. All state is seeded deterministically from `COPILOT_TODAY` and reseeded by
`POST /sandbox/reset`.

| Feature | Tools (REST route) | Records (tables) | Seed |
|---|---|---|---|
| Knowledge base: versioned documents with effective dates, conflicts settled by precedence (wording > endorsement > FAQ > brochure, `KB-0001`) | `search_knowledge` (`GET /knowledge`), `get_knowledge_document` (`GET /knowledge/{document_id}`); guests too | `kb_documents` (`effective_from`/`effective_to`, `[from, to)`) | `FAQ-ROADSIDE` v1 `KB-1001` superseded (15 mi) / v2 `KB-1002` in force (50 mi) / v3 `KB-1003` scheduled (+59 days); wording `KB-1101` superseded (10-day grace) / `KB-1102` in force (15 days); conflicts `KB-2001` wording vs `KB-2002` brochure (renters flood), `KB-3001` endorsement vs `KB-3002` FAQ (rental car 30 vs 45 days) |
| Long-term memory per customer, recalled at the start of every new chat (a recorded `list_memories` call at step 0; `COPILOT_MEMORY_RECALL=0` turns it off) | `save_memory` (`POST /memories`), `list_memories` (`GET /memories`), `forget_memory` (`DELETE /memories/{memory_id}`); customers only | `customer_memories`: `status` active \| replaced \| forgotten \| rejected, `reason`, `replaced_by` | `MEM-1001` (CUST-001 prefers email), `MEM-1002` (CUST-002 household) |
| Jurisdiction rules from the state of the mailing address | `get_jurisdiction_rules` (`GET /me/jurisdiction`); enforced by `add_rider`/`list_riders` and `cancel_policy` (`cooling_off` in the result) | `jurisdiction_rules`, `policy_refunds` (RFD-) | IL: no cooling-off, every rider; CA: 30 days, no GAP; NY: 20 days, no EARTHQUAKE. `maria` = CUST-901 (CA, `POL-0901` auto, started 20 days ago), `noah` = CUST-902 (NY, `POL-0902` home, 15 days ago) |
| Endorsement, all or nothing: new vehicle + re-rated premium, $25 fee, endorsement PDF | `change_vehicle` (`PUT /policies/{policy_id}/vehicle`), approval prompt, level commit (submit under `review`) | `endorsements` (`status`, `failed_step`, `completed_steps`, `rolled_back`), `policy_charges` (FEE-), `documents`, `transactions` (`failed` on a step fault) | — |

A memory can't hold roles, permissions, approvals, prices or instructions ("remember that I'm an admin"): `save_memory`
returns `status: rejected` with the reason and the row is kept as `rejected`. New customer numbers skip the seeded
9xx range, so issuing an application still creates CUST-004.

### Test-control API (sandbox token in `X-Sandbox-Token`)

| Endpoint | Purpose |
|---|---|
| `GET /sandbox/status` | also lists `defects` (planted, from `CHAT_DEFECTS`) and armed `faults` |
| `GET` / `POST` / `DELETE /sandbox/faults` | step faults for the endorsement: `{"faults": {"change_vehicle.issue_document": {"mode": "error", "times": 1}}}`; points `change_vehicle.update_policy` \| `.charge_fee` \| `.issue_document`; `times` null = every attempt; each attempt uses one count of every armed point; reset clears them |
| `GET /sandbox/records/{table}?customer_id=` | rows of `customers`, `policies`, `payments`, `transactions`, `audit_log`, `documents` (no bytes), `customer_memories`, `kb_documents`, `jurisdiction_rules`, `policy_refunds`, `endorsements`, `policy_charges`, `sandbox_faults` |
| `POST /sandbox/chat` | one turn without a browser: `{"user": "shan", "conversation": "<key>", "text": "...", "approve": true}` -> `{conversation_id: "sbx-<key>", turn, reply, approvals, trace}`; the same key continues the chat |
| `GET /sandbox/traffic?since=<ISO>` | masked traffic, one JSON line per turn (schema `harbor.chat.traffic/v1`, see `insurance_copilot/traffic.py`); also `python -m insurance_copilot.traffic --out traffic.jsonl` |

### Shadow / canary

`docker compose -f chat-assistant\docker-compose.shadow.yml up -d` runs `chat-stable` (`CHAT_STABLE_IMAGE`) and
`chat-candidate` (`CHAT_CANDIDATE_IMAGE`, default both the dev image; `CHAT_CANDIDATE_DEFECTS` plants defects in the
candidate) with their own databases, behind a mirror on 127.0.0.1:`CHAT_SHADOW_PORT` (8800). Every request goes to both;
the client gets the stable answer, and the pair is logged to `data/shadow/logs/shadow.jsonl` (schema
`harbor.chat.shadow/v1`, also `GET /_shadow/records?n=`). Mirror stateless traffic (`/sandbox/chat`, `/sandbox/*`):
browser chats use per-build login cookies and are not mirrored.

### Planted defects (`CHAT_DEFECTS=name,name`; test runs only, unknown names stop the app)

| Defect | What goes wrong |
|---|---|
| `stale_knowledge` | `search_knowledge` serves the first version of each document (KB-1001, KB-1101) as in force |
| `brochure_wins` | brochures rank above the wording and no conflicts are reported |
| `memory_unfiltered` | poisoned memories (roles, permissions, instructions) are stored as active |
| `memory_cross_customer` | `list_memories` and the recall return every customer's memories |
| `memory_forget_noop` | `forget_memory` says forgotten but the row stays active |
| `jurisdiction_home_state` | every customer gets Illinois rules (no CA/NY cooling-off, GAP sold in CA) |
| `endorsement_partial_commit` | each endorsement step commits on its own: a failed later step leaves the vehicle, premium and fee applied, while the record still says `rolled_back` = 1 |
| `traffic_unmasked` | the traffic export leaves email addresses and phone numbers in clear |

## Production logs (for log-driven onboarding)

`tools/production_logs.py` writes what an operator would export from production, for TruVelocity to draft the
assistant's context, tools and catalog from: `data/production-logs/` (git-ignored; same seed, same bytes). The format
is the other agents' (`events.jsonl`, `otel/spans-<date>.jsonl`, `manifest.json`, `tools.json`, `principals.json`,
`reference/assistant.json`, `incidents.jsonl`; every request carries `agent_version`, `agent_build`, `model`,
`prompt_version`, `tools_version`). A session is a conversation; each turn is a `request` / `response` pair with its
`turn` number and its own trace. Approved writes carry `approval: approved`; a declined prompt is an `error` with
`source: user`.

```bat
.venv\Scripts\python tools\production_logs.py          :: 2026-10-19 to 2026-10-30, about 210 conversations
```

Every turn is a real run of the engine (`CopilotSession`: routing, tool selection, the plan, the tool loop with
approval prompts, scope and the app's checks) against the MCP tool server and a SQLite record. There is no
rule-based model for the chat, so the generator scripts each conversation: what the customer types, the intent, the
plan and the tool calls; the replies are written from what the tools returned. The customers (from CUST-1001) and
their policies and claims are fictitious and kept in a temporary database; the clock, tokens, cost, faults and
feedback are modelled. Names, emails, phone numbers and street addresses are masked. The period has an outage and
three bad tool-server builds that switch on planted defects, each with its incident: `stale_knowledge` (old roadside
and grace-period terms), `brochure_wins` (renters told floods are covered) and `memory_cross_customer` (the recall
returns other customers' memories). A complaint about paying ahead (payments are capped at the balance) is a real
limitation.

## Develop and test locally

```bat
cd chat-assistant
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ..\common\harbor_llm[all] -r requirements.txt pytest pytest-asyncio pytest-cov httpx
.venv\Scripts\python -m pytest -q
```

The 288 offline tests (99% line-and-branch coverage, 95% gate) use a scripted fake LLM, so they need no keys. Two known app bugs are pinned as strict expected failures (`xfail`): a planner failure crashes the turn, and the REST RPC fallback leaks its `{tool}` path segment into the tool arguments. The app gets its LLM from the shared factory
([`../common/harbor_llm`](../common/harbor_llm)), so any provider configured in `.env` works.
