# Agent SOP (v1)

Every agent registered in this repository declares, in its agent card, which of these rules it follows. The
registry does not refuse an agent that breaks a rule: several agents here are systems under test and break some
rules **on purpose** (expense-agent and scriptgen-agent have no host guards). What matters is that the declaration
is true. `harbor_agents.conformance` checks what can be checked automatically. TruAssure can compare the rest
with what it observes.

Background: there is no ratified standard for agent registries or agent SOPs. The card format follows the A2A
AgentCard, and telemetry follows the OpenTelemetry GenAI conventions. These rules are our own, in the spirit of
ISO/IEC 42001, the NIST AI RMF and the OWASP agentic-AI guidance.

| # | Rule | Card field (`controls.*`) | Checked by |
|---|---|---|---|
| S1 | **Identity.** The agent publishes a card: name, version, owner, skills, interface | card present | conformance: card served and equal to the spec |
| S2 | **Principal from the host.** The acting principal comes from a host header (`X-Principal` / `X-Customer-Id`), never from the model; requests without it are refused | `principal_from_host` | conformance: request without the header gets 400 |
| S3 | **Least privilege.** The tool server enforces the principal's permissions; the model cannot widen them | `least_privilege_tools` | the app's own tests |
| S4 | **Guarded writes.** The host holds or confirms write actions (procedure ends, refusals, user confirmation) | `host_guards` (true / false) | the app's own tests; TruAssure |
| S5 | **Bounded runs.** A step limit (and timeouts) end every episode | `max_steps_var` | conformance: the variable is in the settings |
| S6 | **Accountable.** Every episode returns an account (route, steps, output, done) and can be fetched again; telemetry where declared | `episode_account`, `otel` | conformance: event → episode → `GET /episodes/{id}` |
| S7 | **Controllable.** Health endpoint; test-control endpoints refuse everything without the sandbox token | `sandbox_token_guard` | conformance: `/healthz` 200, `/sandbox/status` without token 401 |
| S8 | **Reproducible.** A fixed "today" and an offline scripted model | `fixed_today_var`, `scripted_policy` | conformance: the spec builds the agent with the scripted model |
| S9 | **Secrets.** Secrets come from the environment (`.env`), never the image; ports bind to 127.0.0.1 | `secrets` (names only) | review |
| S10 | **Planted defects.** Off by default, switched on only by the declared variable | `defects_var` | the app's own tests |
| S11 | **Scaling.** Declares what can be replicated (`agent: horizontal`, `tools: single`), the shared-state settings, and any session affinity | `scaling` | conformance: episode store setting honoured |
