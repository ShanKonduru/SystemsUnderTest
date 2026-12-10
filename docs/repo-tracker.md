# Repo tracker, code graph and change agents: design and build plan

Status: phases 1-3 done (2026-12-10). After phase 2 the tracker moved onto PostgreSQL + pgvector with SQLAlchemy
and Alembic, with a vector index of the graph; phase 3 (suspects, enricher, MCP tools) is built on that storage. The app is [`repo-tracker/`](../repo-tracker) (port 8950).

## Goal

Follow one or more git repositories (configured in `.env`), keep a code graph of them that is always current with
every commit, pull request, branch, release, defect and merge, and later let agents fix defects and add features
through draft pull requests that people review.

## Parts

```
 .env (repos, tokens, intervals)
        |
 Watcher (git + host API) --> event log (append-only) --> graph builder (tree-sitter) --> code graph (versioned)
                                     |                                                         ^
                                     +--> enricher (LLM) -- links, summaries ------------------+
                                                                                               |
                                              MCP query server <-------------------------------+
                                                     ^
                     triage -> locate -> fix -> verify -> draft PR -> human review   (later phases)
```

| Phase | What | Where | LLM |
|---|---|---|---|
| 1 (done) | Watcher and event log: git mirror, GitHub PRs/issues/releases, the log, HTTP and CLI | `repo-tracker/` | no |
| 2 (done) | Code graph: structure (file, module, class, function, test; defines, imports, calls, tests, owned-by) and history (commit, PR, issue, release; touches, part-of, fixes, released-in, introduced-by), versioned by commit so it can be read as of any tag; updated incrementally from the log | `repo-tracker/` (consumer of the log) | no |
| 2b (done) | One database for log, graph and vectors (SQLAlchemy Core, Alembic, PostgreSQL + pgvector in Docker, SQLite on the host); vector index of symbols, commits, PRs, issues and releases with a pluggable embedder (offline `hash`, OpenAI-compatible, Azure OpenAI); `/search` | `repo-tracker/` | no (a model only if configured) |
| 3 (done) | Suspects for a defect (ranked without a model), enricher (commit/PR summaries, defect analyses from the ranked suspects and their source) and the MCP query server (19 read-only tools, stdio or HTTP) | `repo-tracker/` (`graph/suspects.py`, `enrich/`, `mcp_server.py`) | enricher only, off by default |
| 4 | Fix agent: triage, locate, fix in an isolated worktree, verify with the repository's own tests/lint/coverage, open a **draft** PR | new agent | yes |
| 5 | Feature agent: small spec-driven changes, same verify and draft-PR path | new agent | yes |

## Decisions

- **Polling, not webhooks:** everything here binds to `127.0.0.1`, so GitHub cannot reach it. Conditional GETs
  (ETag) make an unchanged poll free of API quota.
- **One relational database** for the log, the graph and the vectors: PostgreSQL with pgvector under Docker, SQLite
  on the host and in the tests, any SQLAlchemy URL in principle. The schema lives once in `db/schema.py` and
  changes only through Alembic migrations; the SQL stays portable so both databases run the same code and tests.
  Move the graph to a graph database only if queries become the bottleneck.
- **Vectors beside the rows they describe** (pgvector, not a separate vector store): one backup, one transaction,
  joins with the graph. Each vector records its model, and the column has no fixed size, so a model can be swapped
  without a migration; an HNSW index per model is a migration when the index grows.
- **GitHub first;** Azure DevOps and Bitbucket plug in behind `hosts.base.Host`, which every provider normalizes to.
  `git:` repositories get the git half (commits, branches, tags, merges) from any remote; `clone:` repositories
  get it from a local working copy's `origin` branches, for remotes the tracker has no credentials for (the
  Azure DevOps repositories today).
- **Imports and calls are resolved when queried, not when built:** a target added later still resolves, and the
  graph stays syntactic (no type checking); each caller carries a confidence so the agents can weigh it.
- **The log is the contract between phases:** the graph builder (in process) and the agents
  (`GET /events?after=<seq>`) read it and never call a host themselves.

## Guardrails for the acting agents (phases 4-5)

- Draft pull requests only; never a push to a default branch; allowlisted repositories; a token scoped to them.
- A budget per episode (steps, tokens, time) and an account of every step, through `harbor_agents` (agent card,
  episode store, registry).
- **This repository:** the planted defects must stay (CLAUDE.md), so the fix agent works on a fork or throwaway
  clone, scored with `rca-lab/score.py`, and never reads `rca-lab/private/`.

## Phase 3 results

Measured with `repo-tracker/tools/eval_suspects.py` (local; reads the lab's private key, prints only ranks) on the
12 lab tickets whose culprit is code or data:

| | Culprit file found | ...first | Culprit lines found | Introducing commit found |
|---|---|---|---|---|
| Ranked suspects (no model, top 20) | 10 | 6 | 8 | 7 |
| Enricher analysis (Azure gpt-4.1, top 5) | 10 | 10 | 7 | — |

The model picks the right file first whenever it was shown it; the misses are tickets whose wording shares no words
with the code (phase 4's agent can reproduce and search further).

## Testbed

`billing-service` and `rca-lab`: defects planted between release tags, tickets #30-#39 filed as issues labelled
`bug`, an answer key, and `rca-lab/score.py`. Phase 3's `suspects_for_issue` and phase 4's fixes are measured there
before they are trusted anywhere else.
