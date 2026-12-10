# Repo tracker

Follows one or more git repositories and keeps an append-only log of everything that happens in them: commits,
merges, branches, tags, pull requests, issues (defects among them) and releases. It is phase 1 of the plan in
[docs/repo-tracker.md](../docs/repo-tracker.md); the code graph and the agents that act on it read this log.
**No LLM.** Port 8950.

## Run

```bat
cd repo-tracker
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ..\common\harbor_agents -r requirements.txt
set TRACKER_REPOS=ShanKonduru/SystemsUnderTest
.venv\Scripts\python -m repo_tracker sync                 :: once, prints one line per repository
.venv\Scripts\python -m repo_tracker events --kind "pr.*"  :: read the log
.venv\Scripts\python -m repo_tracker serve                 :: the service, polling every TRACKER_POLL_SECONDS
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
| `TRACKER_DATA` | `repo-tracker/data` | `tracker.db` (the log) and `mirrors/` (bare clones) |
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

## Adding a host

Subclass `hosts.base.Host` (default branch, pulls, issues, releases, each normalized to the shapes in its docstring),
add it to `hosts.make_host` and its name to `repos.PROVIDERS`. Azure DevOps and Bitbucket are planned this way.

## Tests

`python -m pytest -q --cov` (95% branch coverage gate; install `pytest pytest-asyncio pytest-cov ruff`), `ruff check
repo_tracker tests`. Offline: the git tests build real repositories in a temporary folder, GitHub is a fake.
