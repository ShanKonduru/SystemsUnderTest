# Repo tracker

Follows one or more git repositories and keeps an append-only log of everything that happens in them: commits,
merges, branches, tags, pull requests, issues (defects among them) and releases, and builds a **code graph** of
them from that log (phases 1 and 2 of [docs/repo-tracker.md](../docs/repo-tracker.md); the agents of the later
phases read both). **No LLM.** Port 8950.

## Run

```bat
cd repo-tracker
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ..\common\harbor_agents -r requirements.txt
set TRACKER_REPOS=ShanKonduru/SystemsUnderTest
.venv\Scripts\python -m repo_tracker sync                 :: once, prints one line per repository
.venv\Scripts\python -m repo_tracker events --kind "pr.*"  :: read the log
.venv\Scripts\python -m repo_tracker serve                 :: the service, polling every TRACKER_POLL_SECONDS
.venv\Scripts\python -m repo_tracker graph stats             :: the code graph (also: find, symbol, file, changes...)
```

Docker (from the repository root): `docker compose -f repo-tracker/docker-compose.yml up -d --build`. Needs `git`
on the PATH when run outside Docker.

## Configuration (root `.env`)

| Variable | Default | What |
|---|---|---|
| `TRACKER_REPOS` | — | Comma-separated: `owner/name` or `github:owner/name` (GitHub: git + PRs, issues, releases), `git:<url or path>` (any remote, git only) |
| `TRACKER_GITHUB_TOKEN` | `GITHUB_TOKEN` | Read access to private repositories; raises the API limit from 60 to 5000 requests an hour. Sent to git as an HTTP header, never on a command line |
| `TRACKER_POLL_SECONDS` | `300` | Seconds between polls; `0` = only on `POST /sync` or the `sync` command |
| `TRACKER_TOKEN` | — | Needed by `POST /sync`; empty = refused |
| `TRACKER_DEFECT_LABELS` | `bug,defect` | Issues with any of these labels (any case) are defects |
| `TRACKER_BACKFILL_COMMITS` | `0` | First sync of a repository: log at most this many of its newest commits (`0` = all) |
| `TRACKER_DATA` | `repo-tracker/data` | `tracker.db` (the log), `graph.db` (the code graph) and `mirrors/` (bare clones) |
| `TRACKER_GRAPH` | `1` | Build the code graph after every sync (`0` = off) |
| `TRACKER_GRAPH_HISTORY` | `full` | First build: `full` replays the default branch's history, `tip` parses only its tip |
| `TRACKER_GRAPH_EXCLUDE` | `.git,node_modules,.venv,venv,__pycache__,dist,build,bin,obj,*.min.js` | Path segments or globs left out of the graph |
| `TRACKER_GRAPH_MAX_FILE_KB` | `512` | Larger files are listed but not parsed |
| `TRACKER_GITHUB_API`, `TRACKER_GITHUB_GIT` | `https://api.github.com`, `https://github.com` | For GitHub Enterprise |

## How it works

Each sync of a repository:

1. **git**: fetches `refs/heads/*` and `refs/tags/*` into a bare mirror, compares the tips with the last sync and
   logs new commits (each once, on the first ref that brought it, default branch first), merges, and branch and
   tag changes. A non-fast-forward update is `forced: true`.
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
| `GET /healthz` | Status, tracked repositories, last seq, whether a sync is running |
| `GET /repos`, `GET /repos/{key}` | Default branch, last sync, last error, event count |
| `GET /events?after=&repo=&kind=&limit=` | The log, oldest first; `kind` is exact or a family (`pr.*`); `limit` 1-1000; answer has `last_seq` to pass as the next `after` |
| `POST /sync[?repo=]` | Sync now; `Authorization: Bearer <TRACKER_TOKEN>` or `X-Tracker-Token` |

One service per database: it holds a single-writer lock beside `tracker.db` (as does the `sync` command).

## Code graph

`graph.db` is derived: delete it and the next sync (or `python -m repo_tracker graph build`) rebuilds it from the log
and the mirrors.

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

## Adding a host

Subclass `hosts.base.Host` (default branch, pulls, issues, releases, each normalized to the shapes in its docstring),
add it to `hosts.make_host` and its name to `repos.PROVIDERS`. Azure DevOps and Bitbucket are planned this way.

## Tests

`python -m pytest -q --cov` (95% branch coverage gate; install `pytest pytest-asyncio pytest-cov ruff`), `ruff check
repo_tracker tests`. Offline: the git and graph tests build real repositories in a temporary folder, GitHub is a
fake.
