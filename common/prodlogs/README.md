# prodlogs: shared machinery for the agents' production-log generators

`harbor_prodlogs.py` is used by `scriptgen-agent/tools/production_logs.py`, `claims-agent/tools/production_logs.py`
and `expense-agent/tools/production_logs.py`. Each generator runs its real agent (rule-based model, in-process MCP
tool server, SQLite record) over a simulated production period. It writes what an operator would export for
TruVelocity's log-driven onboarding to `<app>/data/production-logs/` (git-ignored).

This module holds what the three agents share: the simulated clock, the model's tokens and latencies, the tool
server's latencies and faults, the deployment timeline (model, prompt and tool-server versions, and the agent's
build), the masking, and the two export formats:

- `events.jsonl`: one event per line in time order, keyed by `session_id`: `request`, `intent`, `llm_call`,
  `tool_call`, `error`, `response`, `feedback`;
- `otel/spans-<date>.jsonl`: OpenTelemetry GenAI spans (OTLP/JSON, semconv 1.37), one `ExportTraceServiceRequest`
  per session.

It is not a package and is not in any image: the generators put this folder on `sys.path`, and it needs only
`harbor_llm`. Everything app-specific (traffic, the timeline's dates and defects, incidents, the record's book of
claims or reports) stays in each app's generator. Each app's `tests/test_production_logs.py` covers it.
