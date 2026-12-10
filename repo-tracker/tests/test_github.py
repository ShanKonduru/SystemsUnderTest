from __future__ import annotations

import httpx
import pytest
from conftest import API, raw_issue, raw_pull, raw_release

from repo_tracker.hosts import GitHubHost, Host, HostError, RateLimited, make_host
from repo_tracker.repos import RepoSpec


@pytest.fixture
def host(store, transport) -> GitHubHost:
    h = GitHubHost("acme/widgets", store, token="ghp_t", api=API, git_base="https://github.com",
                   transport=transport)
    yield h
    h.close()


def test_make_host(settings, store, transport):
    gh = make_host(RepoSpec("github", "acme/widgets", "acme/widgets"), settings, store, transport)
    assert isinstance(gh, GitHubHost) and gh.clone_url.endswith("remotes/acme/widgets.git")
    gh.close()
    plain = make_host(RepoSpec("git", "legacy", "/x/legacy.git"), settings, store)
    assert type(plain) is Host and plain.clone_url == "/x/legacy.git"
    assert plain.default_branch() is None and plain.pulls(None) is None
    assert plain.issues(None) is None and plain.releases() is None
    plain.close()


def test_headers_and_default_branch(host, github):
    assert host.clone_url == "https://github.com/acme/widgets.git"
    assert host.default_branch() == "main"
    sent = github.requests[0]
    assert sent.headers["authorization"] == "Bearer ghp_t"
    assert sent.headers["x-github-api-version"] == "2022-11-28"


def test_pulls_paginate_normalize_and_stop_at_since(host, github, monkeypatch):
    monkeypatch.setattr("repo_tracker.hosts.github.PER_PAGE", 2)
    github.pulls = [raw_pull(n, updated=f"2026-11-0{n}T00:00:00Z") for n in range(1, 6)]
    github.pulls[0] |= {"state": "closed", "merged_at": "2026-11-01T00:00:00Z", "labels": [{"name": "z"},
                                                                                             {"name": "a"}]}
    every = host.pulls(None)
    assert [p["number"] for p in every] == [5, 4, 3, 2, 1]
    merged = every[-1]
    assert merged["state"] == "merged" and merged["merge_commit_sha"] == "m" * 40 and merged["labels"] == ["a", "z"]
    assert every[0]["state"] == "open" and every[0]["merge_commit_sha"] is None
    assert every[0]["head_ref"] == "feature/5" and every[0]["author"] == "dana"
    assert [p["number"] for p in host.pulls("2026-11-04T00:00:00Z")] == [5, 4]


def test_issues_skip_pull_requests_and_pass_since(host, github):
    github.issues = [raw_issue(1, labels=("bug",)), raw_issue(2, pull=True),
                     raw_issue(3, updated="2026-11-05T00:00:00Z", state="closed", closed_at="2026-11-05T00:00:00Z")]
    assert [i["number"] for i in host.issues(None)] == [1, 3]
    assert [i["number"] for i in host.issues("2026-11-02T00:00:00Z")] == [3]
    assert "since=2026-11-02" in str(github.requests[-1].url)
    assert host.issues(None)[0]["labels"] == ["bug"]


def test_releases_leave_out_drafts(host, github):
    github.releases = [raw_release(1, "v1.0.0"), raw_release(2, "v1.1.0", name="One one", prerelease=True),
                       raw_release(3, "v2.0.0", draft=True)]
    out = host.releases()
    assert [(r["id"], r["name"], r["prerelease"]) for r in out] == [(2, "One one", True), (1, "v1.0.0", False)]


def test_unchanged_listing_is_served_from_the_etag_cache(host, github):
    github.issues = [raw_issue(1)]
    first = host.issues(None)
    assert host.issues(None) == first
    assert github.not_modified == 1
    assert github.requests[-1].headers["if-none-match"].startswith('"')


def test_no_etag_no_cache(host, github, store):
    github.etags = False
    host.issues(None)
    assert store.cached(f"{API}/repos/acme/widgets/issues?state=all&sort=updated&direction=asc&per_page=100") is None


def test_errors(host, github):
    github.rate_limited = True
    with pytest.raises(RateLimited, match="TRACKER_GITHUB_TOKEN"):
        host.pulls(None)
    github.rate_limited = False
    github.fail = {"/releases": 404}
    with pytest.raises(HostError, match="not found"):
        host.releases()
    github.fail = {"/issues": 502}
    with pytest.raises(HostError, match="502"):
        host.issues(None)
    github.fail = {}
    github.down = True
    with pytest.raises(HostError, match="unreachable"):
        host.default_branch()


def test_secondary_rate_limit_uses_retry_after(store):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "60"})

    h = GitHubHost("acme/widgets", store, api=API, transport=httpx.MockTransport(handler))
    with pytest.raises(RateLimited, match="reset 60"):
        h.releases()
    assert "authorization" not in {k.lower() for k in h.http.headers}
    h.close()
