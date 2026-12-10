"""Code hosts. Add a provider by subclassing Host and adding it to make_host (and to repos.PROVIDERS)."""

from __future__ import annotations

import httpx

from repo_tracker.config import Settings
from repo_tracker.hosts.base import CloneHost, Host, HostError, RateLimited, Snapshot
from repo_tracker.hosts.github import GitHubHost
from repo_tracker.repos import RepoSpec
from repo_tracker.store import Store

__all__ = ["CloneHost", "GitHubHost", "Host", "HostError", "RateLimited", "Snapshot", "make_host"]


def make_host(spec: RepoSpec, settings: Settings, store: Store,
              transport: httpx.BaseTransport | None = None) -> Host:
    if spec.provider == "github":
        return GitHubHost(spec.location, store, token=settings.github_token_for(spec.location), api=settings.github_api,
                          git_base=settings.github_git, timeout=settings.http_timeout, transport=transport)
    if spec.provider == "clone":
        return CloneHost(spec.location)
    return Host(spec.location)
