# Repo tracker

Follows one or more git repositories and keeps an append-only log of everything that happens in them: commits,
merges, branches, tags, pull requests, issues (defects among them) and releases, builds a **code graph** of them from
that log, embeds what the graph knows into a **vector index** for similarity search, ranks the code each defect is
most likely about, and serves it all as **MCP tools** (phases 1-3 of [docs/repo-tracker.md](../docs/repo-tracker.md)).
An optional **enricher** (an LLM, off by default) summarizes changes and analyses defects. Everything lives
in one database: **PostgreSQL with pgvector** under Docker, SQLite by default on the host, any SQLAlchemy URL in
general; the schema is changed only through **Alembic** migrations. Ports 8950 (HTTP) and 9950 (MCP over HTTP).

## Run with Docker (PostgreSQL + pgvector)

In the root `.env`: `TRACKER_DB_PASSWORD` (letters and digits), `TRACKER_REPOS`, `TRACKER_TOKEN`, and for private
GitHub repositories `TRACKER_GITHUB_TOKEN`. Then, from the repository root:

```bat
docker compose --env-file .env -f repo-tracker\docker-compose.yml up -d --build
curl http://127.0.0.1:8950/healthz
curl -X POST -H "Authorization: Bearer %TRACKER_TOKEN%" http://127.0.0.1:8950/sync
curl "http://127.0.0.1:8950/search?q=premium+rounding&kind=symbol,commit"
```

Two containers: `db` (PostgreSQL 17 + pgvector, volume `tracker-pg`, on `127.0.0.1:5433` for psql or a SQL client:
user and database `tracker`) and `repo-tracker` (migrates the database on start, then polls). Git mirrors stay in
`repo-tracker/data/mirrors` on the host. `TRACKER_SOURCES` (a host folder) is mounted read-only at `/sources`, for
working copies tracked as `clone:/sources/<folder>` (see below). `TRACKER_DB_IMAGE` replaces the database image
(e.g. a mirror registry).

## Run on the host

```bat
cd repo-tracker
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ..\common\harbor_agents -r requirements.txt
set TRACKER_REPOS=ShanKonduru/SystemsUnderTest
.venv\Scripts\python -m repo_tracker sync                 :: once, prints one line per repository
.venv\Scripts\python -m repo_tracker events --kind "pr.*"  :: read the log
.venv\Scripts\python -m repo_tracker serve                 :: the service, polling every TRACKER_POLL_SECONDS
.venv\Scripts\python -m repo_tracker graph stats             :: the code graph (also: find, symbol, file, changes...)
.venv\Scripts\python -m repo_tracker graph suspects 39       :: the code issue #39 is most likely about
.venv\Scripts\python -m repo_tracker mcp                     :: the MCP query server on stdio (--http for port 9950)
claude mcp add repo-graph -- D:\...\repo-tracker\.venv\Scripts\python -m repo_tracker mcp   :: use it from Claude Code
.venv\Scripts\python -m repo_tracker search "premium rounding" --kind symbol
```

Without `TRACKER_DATABASE_URL` this uses SQLite in `data/tracker.db`; to use the Docker database from the host,
`set TRACKER_DATABASE_URL=postgresql+psycopg://tracker:<password>@127.0.0.1:5433/tracker`. Needs `git` on the PATH.

## Database and migrations

Every table is defined once, in `repo_tracker/db/schema.py` (SQLAlchemy Core): the event log (`events`, `repos`,
`refs`, `items`, `cursors`, `http_cache`), the code graph (`revisions`, `files`, `symbols`, `code_refs`, `owners`,
`commits`, `commit_files`, `commit_symbols`, `pulls`, `pull_commits`, `issues`, `fixes`, `releases`,
`graph_cursors`) and `embeddings`. Migrations are in `repo_tracker/migrations/versions` (Alembic). The service and
every command upgrade the database to the newest migration when they open it (`TRACKER_DB_AUTO_MIGRATE=0` turns
that off). To change the schema:

```bat
:: 1. edit repo_tracker\db\schema.py   2. write the migration from the difference   3. read it, then apply it
.venv\Scripts\python -m repo_tracker db revision -m "add pull request reviewers" --autogenerate
.venv\Scripts\python -m repo_tracker db upgrade
.venv\Scripts\python -m repo_tracker db current            :: also: history, downgrade <rev>
```

(`alembic upgrade head` and `alembic revision --autogenerate` from `repo-tracker/` do the same; `alembic.ini` takes
the URL from `TRACKER_DATABASE_URL`.) A test fails when `schema.py` and the migrations disagree. The tracker's SQL
is portable (`?` placeholders, no dialect functions; upserts use each dialect's `ON CONFLICT`), so PostgreSQL and
SQLite run the same code and the same tests; another SQLAlchemy database works with a delete-then-insert upsert.
Times are ISO text and documents JSON text on every database.

To change database: point `TRACKER_DATABASE_URL` (host) or `TRACKER_DOCKER_DATABASE_URL` (container) at it; the
first start creates the schema. Nothing moves data between databases: the graph and the vectors are derived and
rebuild themselves, and the log is rebuilt by the first sync from the repositories (git history in full; pull
requests, issues and releases as they are now).

## Configuration (root `.env`)

| Variable | Default | What |
|---|---|---|
| `TRACKER_REPOS` | — | Comma-separated: `owner/name` or `github:owner/name` (GitHub: git + PRs, issues, releases), `git:<url or path>` (any remote, git only) |
| `TRACKER_GITHUB_TOKEN` | `GITHUB_TOKEN` | Read access to private repositories; raises the API limit from 60 to 5000 requests an hour. Sent to git as an HTTP header, never on a command line |
| `TRACKER_GITHUB_TOKENS` | � | A token per owner account, `owner:token,owner2:token2`, for repositories of several accounts: a fine-grained token reaches only the repositories of the account that made it. Owners not listed use `TRACKER_GITHUB_TOKEN` |
| `TRACKER_POLL_SECONDS` | `300` | Seconds between polls; `0` = only on `POST /sync` or the `sync` command |
| `TRACKER_TOKEN` | — | Needed by `POST /sync`; empty = refused |
| `TRACKER_DEFECT_LABELS` | `bug,defect` | Issues with any of these labels (any case) are defects |
| `TRACKER_BACKFILL_COMMITS` | `0` | First sync of a repository: log at most this many of its newest commits (`0` = all) |
| `TRACKER_DATABASE_URL` | SQLite `data/tracker.db` | Any SQLAlchemy URL; Docker sets `postgresql+psycopg://tracker:...@db:5432/tracker` |
| `TRACKER_DB_AUTO_MIGRATE` | `1` | Upgrade the database to the newest migration on start |
| `TRACKER_DB_PASSWORD`, `TRACKER_DB_PORT` | —, `5433` | Docker only: the `db` container's password and its port on 127.0.0.1 |
| `TRACKER_SOURCES` | `repo-tracker/data/sources` | Docker only: host folder mounted read-only at `/sources` (for `clone:` repositories) |
| `TRACKER_DATA` | `repo-tracker/data` | `mirrors/` (bare clones), the single-writer lock, and the SQLite database when no URL is set |
| `TRACKER_GRAPH` | `1` | Build the code graph after every sync (`0` = off) |
| `TRACKER_GRAPH_HISTORY` | `full` | First build: `full` replays the default branch's history, `tip` parses only its tip |
| `TRACKER_GRAPH_EXCLUDE` | `.git,node_modules,.venv,venv,__pycache__,dist,build,bin,obj,*.min.js` | Path segments or globs left out of the graph |
| `TRACKER_GRAPH_MAX_FILE_KB` | `512` | Larger files are listed but not parsed |
| `TRACKER_ENRICH` | `0` | `1` = run the enricher (an LLM) after every sync |
| `TRACKER_ENRICH_KINDS` | `issues,pulls` | What it analyses: `issues` (defects), `pulls`, `commits` (default branch) |
| `TRACKER_ENRICH_MAX` | `20` | Subjects per sync at most; the rest wait for the next one |
| `TRACKER_LLM_PROVIDER` | `DEFAULT_LLM_PROVIDER` | The enricher's model (harbor_llm: ANTHROPIC, AZURE, OPENAI, ..., SCRIPTED) |
| `TRACKER_MCP_TOKEN` | — | Bearer token of the MCP server over HTTP; empty = refused (stdio needs none) |
| `TRACKER_GITHUB_API`, `TRACKER_GITHUB_GIT` | `https://api.github.com`, `https://github.com` | For GitHub Enterprise |
| `TRACKER_EMBED` | `1` | Refresh the vector index after every graph build (`0` = off) |
| `TRACKER_EMBED_PROVIDER` | `hash` | `hash` (offline, lexical), `openai` (any OpenAI-compatible `/embeddings`: OpenAI, Ollama, LM Studio, vLLM) or `azure` (an Azure OpenAI deployment) |
| `TRACKER_EMBED_URL`, `TRACKER_EMBED_MODEL`, `TRACKER_EMBED_API_KEY` | — | The model's endpoint (OpenAI's by default; Azure: the deployment's full `.../embeddings?api-version=` URL), name and key |
| `TRACKER_EMBED_DIM` | `256` for `hash`, the model's own otherwise | Vector size (models that accept `dimensions`) |
| `TRACKER_EMBED_BATCH` | `64` | Texts per embedding request |

## How it works

Each sync of a repository:

1. **git**: fetches `refs/heads/*` and `refs/tags/*` into a bare mirror (for a `clone:` working copy, its
   `refs/remotes/origin/*` as branches, with `origin/HEAD` as the default branch), compares the tips with the last
   sync and logs new commits (each once, on the first ref that brought it, default branch first), merges, and branch
   and tag changes. A non-fast-forward update is `forced: true`.
2. **host**: lists pull requests and issues updated since the last cursor and all releases, normalizes them
   (`hosts/base.py`), and diffs each against its last snapshot. Every GET is conditional (ETag), so an unchanged
   listing costs no API quota. A rate limit stops the host steps for that round; git still runs.

State and the events it produced are written in one transaction, and event ids are content hashes, so a re-run
never duplicates an event. The first sync logs the repository's whole current state, so a consumer reading from
seq 0 can rebuild everything.

## Events

| Kind | Subject | Payload |
|---|---|---|
| `repo.tracked` | repo key | provider, location, default branch |
| `commit.added` | sha | parents, author, committer, dates, message, subject, files (`status`, `path`, `from` on renames), `ref`, `branch`, `merge` |
| `merge.committed` | sha | a commit with two or more parents (also logged as `commit.added`) |
| `branch.created` / `branch.deleted` | `refs/heads/<b>` | branch, sha |
| `branch.updated` | `refs/heads/<b>` | before, after, forced, commits (up to 200 newest), commit_count |
| `tag.created` / `tag.moved` / `tag.deleted` | `refs/tags/<t>` | tag, sha (or before/after) |
| `pr.opened` / `pr.synchronized` / `pr.edited` / `pr.closed` / `pr.reopened` / `pr.merged` | `pr#<n>` | the PR snapshot; `before` (old head) on synchronized; `changes` on edited |
| `issue.opened` / `issue.edited` / `issue.closed` / `issue.reopened` | `issue#<n>` | the issue snapshot with `defect`; `changes` on edited (a label that makes it a defect shows as `defect: {from: false, to: true}`) |
| `release.published` / `release.edited` / `release.deleted` | `release#<id>` | the release snapshot |

Each event has `seq` (the consumer's cursor), `id`, `repo`, `kind`, `subject`, `occurred_at` (source time, UTC, when
known), `observed_at` and `payload`.

## HTTP

| Endpoint | What |
|---|---|
| `GET /healthz` | Status, tracked repositories, last seq, whether a sync is running, the database's dialect and migration, the embedding model |
| `GET /repos`, `GET /repos/{key}` | Default branch, last sync, last error, event count |
| `GET /events?after=&repo=&kind=&limit=` | The log, oldest first; `kind` is exact or a family (`pr.*`); `limit` 1-1000; answer has `last_seq` to pass as the next `after` |
| `POST /sync[?repo=]` | Sync now; `Authorization: Bearer <TRACKER_TOKEN>` or `X-Tracker-Token` |

One service per data folder: it holds a single-writer lock in `TRACKER_DATA` (as do the `sync`, `graph build` and
`vectors` commands), whatever the database.

## Code graph

The graph is derived: `python -m repo_tracker graph reset [--repo KEY]` empties it, and the next sync (or
`python -m repo_tracker graph build`) rebuilds it from the log and the mirrors.

- **Structure** (files, symbols, imports, calls, CODEOWNERS) is versioned along the default branch: each
  first-parent commit is a revision, and each row says from which revision to which it was true. Any branch, tag or
  sha can be asked about (`at=`): it answers as the newest default-branch revision it contains. Each new commit
  re-parses only the files it changed; a rewritten default branch rewinds to the last revision the new line has.
- **Parsers** (tree-sitter): Python, JavaScript/JSX, TypeScript/TSX, Java, C#, C++. Symbols are classes (also
  interfaces, structs, enums, records), functions, methods and tests (test functions in test files, `@Test`/`[Fact]`
  -style methods, JS/TS `it()`/`test()` blocks); ids are `<path>::<qualified name>`.
- **Resolution happens when asked.** Imports resolve to repository files (Python modules and packages, following
  re-exports through `__init__.py`/`index.*`; relative JS/TS; C++ includes; Java classes and packages; C#
  namespaces). A call names only its callee, so callers come with a confidence: `same_file`, `imports`,
  `same_namespace`, `unique_name`; calls that fit none are counted as `ambiguous`. This is syntactic, not
  type-checked: a dynamic call or a name shared by unrelated classes can be missed or matched wrongly.
- **History** (all branches, from the log): commits and their files; for default-branch commits also the symbols
  they added, modified or removed; pull requests and their commits; issues; "fixes/closes/resolves #N" links from
  commit messages and PR titles; releases (a commit's release is the first one whose tag contains it).

| Endpoint (all take `repo=`, needed when several are tracked) | Answer |
|---|---|
| `GET /graph/stats?at=` | Revision, files by language, symbols by kind, imports and calls |
| `GET /graph/symbols?q=&kind=&at=&limit=` | Symbols by name, qualified name or id; `*` is a wildcard |
| `GET /graph/symbol?id=&at=` | One symbol: owners, the commit that introduced it, callers, callees, tests, history |
| `GET /graph/callers`, `/graph/callees`, `/graph/tests` `?id=&at=` | Each on its own; tests reach through up to 3 callers |
| `GET /graph/file?path=&at=` | Symbols, imports (resolved), importers, owners, history |
| `GET /graph/changes?from=&to=` | Symbols and files added, removed, modified; commits; pull requests |
| `GET /graph/commit?sha=`, `/graph/pull?number=`, `/graph/issue?number=`, `/graph/release?tag=` | History with its links |

The CLI asks the same questions: `python -m repo_tracker graph stats|find|symbol|callers|callees|tests|file|changes|
commit|pull|issue|release ... [--repo KEY] [--at REF]`.

## Vector index

After every graph build each repository's documents are recomputed and only those whose text changed are embedded
again: **symbols** live at the default branch's tip (kind, qualified name, path and the first 60 lines of their
source), **commits** (message and changed files), **pull requests** and **issues** (title, state, labels, defect
flag) and **releases**. Symbols gone from the tip are deleted. Each vector carries its model's name, so two models
never mix: a new model re-embeds everything, and `vectors clear --model <old>` drops the old rows.

The default `hash` embedder is offline and deterministic: it splits identifiers and hashes words and word pairs,
so it matches shared words, not meaning. It is what the tests use and enough to try the search; for real use set
`TRACKER_EMBED_PROVIDER=openai` (e.g. Ollama: `TRACKER_EMBED_URL=http://host.docker.internal:11434/v1/embeddings`,
`TRACKER_EMBED_MODEL=nomic-embed-text`) or `azure`. On PostgreSQL the search runs in the database (pgvector cosine
distance); elsewhere in Python. The `vector` column has no fixed size so models of any size share it; for a large
index add an HNSW index for your model's size in a migration (see `vectors/index.py`).

| Endpoint / command | Answer |
|---|---|
| `GET /search?q=&repo=&kind=&limit=` / `python -m repo_tracker search "q" [--repo] [--kind symbol,commit] [--limit]` | The most similar documents: repo, kind, key (symbol id, sha, number, release id), title, ref (`path:line`, sha, URL, tag), score (cosine similarity) |
| `GET /vectors` / `python -m repo_tracker vectors stats` | Documents by repository, model and kind |
| `python -m repo_tracker vectors refresh [--repo]` / `vectors clear [--repo] [--model]` | Embed what changed now (no fetch) / delete embeddings |

## Suspects for a defect

`GET /graph/suspects?number=N` (MCP `suspects_for_issue`, CLI `graph suspects N`) ranks, without a model, the code
an issue is most likely about (`graph/suspects.py`): functions, methods, classes and configuration or data files,
by the issue's words weighted by how rare they are in the code, names and files the issue mentions, changes in the
window before the revision (since the previous tag), and closeness to other matches. The revision is a version tag
the issue names, else the default branch as it was when the issue was opened. Each suspect carries its reasons and
recent commits; the answer also lists those commits.

`tools/eval_suspects.py` measures this against the RCA lab's answer key (local only; prints per-ticket ranks, no
answers). On the 12 lab tickets whose culprit is code or data: the culprit's file is among the top 20 suspects for
10 (first for 6), its lines for 8, its introducing commit among the suspect commits for 7.

## Enricher

With `TRACKER_ENRICH=1`, every sync ends with the enricher (`enrich/`): it reads the log after its own cursor and asks
the model, through `harbor_llm` structured output, for
- a summary, kind, risk and areas of each merged or updated pull request (and default-branch commit, if asked);
- an analysis of each defect: classification, summary, component, severity, suspects and suspect commits with
  reasons, confidence, what is missing. The model sees the top 12 suspects with their source; a suspect or commit it
  names that it was not shown is dropped (`dropped` counts them).
Analyses are stored in the `analyses` table and returned by the commit, pull request and issue queries (`analysis`). A failed
model call is reported in the sync and retried next time. `SCRIPTED` with `LLM_SCRIPT=repo_tracker.enrich.policy:factory`
is a rule-based stand-in for offline runs. With Azure `gpt-4.1` on the 12 lab tickets, the analysis named the
culprit's file first for 10 and its lines for 7.

## Browser UI

`http://127.0.0.1:8950/ui/` (`/` redirects there), served by the tracker itself, read-only, no build step
(`repo_tracker/ui/`: `index.html`, `app.js`, `style.css`). Search by description across all repositories or one,
repository overviews, symbols with their call graph (callers, callees, tests reaching it), source and history, files
with imports and importers, commits, pull requests, issues with their ranked suspects, releases, and what changed
between two revisions. It only calls the GET endpoints above, so it needs no token.

## MCP tools

`python -m repo_tracker mcp` (stdio) or `mcp --http` (streamable HTTP at `127.0.0.1:9950/mcp`, `Authorization: Bearer
<TRACKER_MCP_TOKEN>`; in Docker the `repo-graph-mcp` service). Read-only (`meta.kind: read`, scope `graph:read`):
`list_repos`, `graph_stats`, `find_symbol`, `get_symbol`, `get_source`, `read_file`, `callers_of`, `callees_of`,
`tests_for`, `get_file`, `history_of`, `what_changed_between`, `get_commit`, `get_pull_request`, `list_issues`,
`get_issue`, `suspects_for_issue`, `get_release`, `recent_events`, and `search_code` (similarity search over the
vector index, like `GET /search`: `query`, `repo` optional to search them all, `kinds`, `limit`). Each takes `repo`
(optional with one repository) and most take `at`. The `repo-graph-mcp` service gets the same `TRACKER_EMBED_*`
settings as the tracker, so `search_code` embeds queries with the model the index was built with.

## Adding a host

Subclass `hosts.base.Host` (default branch, pulls, issues, releases, each normalized to the shapes in its docstring),
add it to `hosts.make_host` and its name to `repos.PROVIDERS`. Azure DevOps and Bitbucket are planned this way.

## Tests

`python -m pytest -q --cov` (95% branch coverage gate; install `pytest pytest-asyncio pytest-cov ruff`), `ruff check
repo_tracker tests`. Offline: the git and graph tests build real repositories in a temporary folder, GitHub and the
embedding APIs are fakes. The suite runs on SQLite; with `TRACKER_TEST_DATABASE_URL` set to a PostgreSQL database
that has pgvector (e.g. the `db` container: `postgresql+psycopg://tracker:<password>@127.0.0.1:5433/tracker_test`)
the same tests run there, each one dropping and re-migrating that database's `public` schema. CI runs both.
