"""GitHub's REST API as a Host: conditional, paginated GETs, normalized into snapshots.

Every GET sends the last ETag for its URL; GitHub answers an unchanged listing with 304, which does not count
against the rate limit, and the cached body is reused.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import httpx

from repo_tracker.hosts.base import Host, HostError, RateLimited, Snapshot
from repo_tracker.store import Store

PER_PAGE = 100
MAX_RELEASE_PAGES = 20
MAX_BODY = 20_000          # characters of an issue's or pull request's description kept in its snapshot


def _labels(item: dict[str, Any]) -> list[str]:
    return sorted(label["name"] for label in item.get("labels") or [])


def _login(user: dict[str, Any] | None) -> str | None:
    return user.get("login") if user else None


def _body(item: dict[str, Any]) -> str:
    return (item.get("body") or "")[:MAX_BODY]


def pull_snapshot(p: dict[str, Any]) -> Snapshot:
    merged = bool(p.get("merged_at"))
    return {
        "number": p["number"], "title": p["title"], "body": _body(p), "state": "merged" if merged else p["state"],
        "draft": bool(p.get("draft")), "author": _login(p.get("user")),
        "head_ref": p["head"]["ref"], "head_sha": p["head"]["sha"], "base_ref": p["base"]["ref"],
        "merge_commit_sha": p.get("merge_commit_sha") if merged else None, "labels": _labels(p),
        "url": p["html_url"], "created_at": p["created_at"], "updated_at": p["updated_at"],
        "closed_at": p.get("closed_at"), "merged_at": p.get("merged_at"),
    }


def issue_snapshot(i: dict[str, Any]) -> Snapshot:
    return {
        "number": i["number"], "title": i["title"], "body": _body(i), "state": i["state"],
        "author": _login(i.get("user")),
        "labels": _labels(i), "url": i["html_url"], "created_at": i["created_at"], "updated_at": i["updated_at"],
        "closed_at": i.get("closed_at"),
    }


def release_snapshot(r: dict[str, Any]) -> Snapshot:
    return {
        "id": r["id"], "tag": r["tag_name"], "name": r.get("name") or r["tag_name"],
        "prerelease": bool(r.get("prerelease")), "target": r.get("target_commitish"),
        "author": _login(r.get("author")), "url": r["html_url"], "created_at": r["created_at"],
        "published_at": r.get("published_at"),
    }


class GitHubHost(Host):
    provider = "github"

    def __init__(self, repo: str, store: Store, *, token: str = "", api: str = "https://api.github.com",
                 git_base: str = "https://github.com", timeout: float = 30,
                 transport: httpx.BaseTransport | None = None) -> None:
        super().__init__(f"{git_base.rstrip('/')}/{repo}.git", token)
        self.repo, self.store = repo, store
        self.api = api.rstrip("/")
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "harbor-repo-tracker"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(headers=headers, timeout=timeout, transport=transport, follow_redirects=True)

    def close(self) -> None:
        self.http.close()

    # ------------------------------------------------------------------ HTTP
    def _get(self, url: str) -> tuple[Any, str | None]:
        """One conditional GET: (body, next page URL)."""
        cached = self.store.cached(url)
        headers = {"If-None-Match": cached[0]} if cached else {}
        try:
            resp = self.http.get(url, headers=headers)
        except httpx.HTTPError as exc:
            raise HostError(f"GitHub API unreachable: {exc}") from exc
        if resp.status_code == 304 and cached:
            return cached[1]["body"], cached[1]["next"]
        if resp.status_code in (403, 429) and (resp.headers.get("x-ratelimit-remaining") == "0"
                                               or "retry-after" in resp.headers):
            reset = resp.headers.get("x-ratelimit-reset") or resp.headers.get("retry-after", "?")
            raise RateLimited(f"GitHub API rate limit reached (reset {reset}); set TRACKER_GITHUB_TOKEN")
        if resp.status_code == 404:
            raise HostError(f"GitHub repository {self.repo} not found, or the token cannot read it")
        if resp.status_code >= 400:
            raise HostError(f"GitHub API {resp.status_code} for {resp.url.path}: {resp.text[:200]}")
        body = resp.json()
        nxt = resp.links.get("next", {}).get("url")
        if etag := resp.headers.get("etag"):
            self.store.cache(url, etag, {"body": body, "next": nxt})
        return body, nxt

    def _url(self, path: str, **params: Any) -> str:
        query = urlencode({k: v for k, v in params.items() if v is not None})
        return f"{self.api}/repos/{self.repo}{path}" + (f"?{query}" if query else "")

    # ------------------------------------------------------------------ Host
    def default_branch(self) -> str | None:
        body, _ = self._get(self._url(""))
        return body.get("default_branch")

    def pulls(self, since: str | None) -> list[Snapshot]:
        # the pulls listing has no "since": walk newest-updated first and stop at the first older one
        out: list[Snapshot] = []
        url: str | None = self._url("/pulls", state="all", sort="updated", direction="desc", per_page=PER_PAGE)
        while url:
            page, url = self._get(url)
            for p in page:
                if since and p["updated_at"] < since:
                    return out
                out.append(pull_snapshot(p))
        return out

    def issues(self, since: str | None) -> list[Snapshot]:
        out: list[Snapshot] = []
        url: str | None = self._url("/issues", state="all", sort="updated", direction="asc", since=since,
                                    per_page=PER_PAGE)
        while url:
            page, url = self._get(url)
            out += [issue_snapshot(i) for i in page if "pull_request" not in i]
        return out

    def releases(self) -> list[Snapshot]:
        out: list[Snapshot] = []
        url: str | None = self._url("/releases", per_page=PER_PAGE)
        for _ in range(MAX_RELEASE_PAGES):
            if not url:
                break
            page, url = self._get(url)
            out += [release_snapshot(r) for r in page if not r.get("draft")]
        return out
