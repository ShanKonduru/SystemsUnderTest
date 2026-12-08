# prodlogs: shared machinery for the agents' production-log generators

`harbor_prodlogs.py` is used by the `tools/production_logs.py` of `scriptgen-agent`, `claims-agent`, `expense-agent`,
`chat-assistant` and `multi-agent-desk`. Each generator runs its real agent (rule-based model, in-process MCP
tool server, SQLite record) over a simulated production period. It writes what an operator would export for
TruVelocity's log-driven onboarding to `<app>/data/production-logs/` (git-ignored).

This module holds what the three agents share: the simulated clock, the model's tokens and latencies, the tool
server's latencies and faults, the deployment timeline (model, prompt and tool-server versions, and the agent's
build), the masking, and the two export formats:

- `events.jsonl`: one event per line in time order, keyed by `session_id`: `request`, `intent`, `llm_call`,
  `tool_call`, `error`, `response`, `feedback`, and `handoff` for agent-to-agent hops (the desk). A chat passes its
  conversation as the session: each turn is a request/response pair with a `turn` number. A tool call the user
  approved carries `approval: approved`; a declined one is an `error` with `source: user`;
- `otel/spans-<date>.jsonl`: OpenTelemetry GenAI spans (OTLP/JSON, semconv 1.37), one `ExportTraceServiceRequest`
  per session (per turn for a chat); a handoff is an `invoke_agent` span with the specialist's calls nested under it.

It is not a package and is not in any image: the generators put this folder on `sys.path`, and it needs only
`harbor_llm`. Everything app-specific (traffic, the timeline's dates and defects, incidents, the record's book of
claims or reports) stays in each app's generator. Each app's `tests/test_production_logs.py` covers it.
