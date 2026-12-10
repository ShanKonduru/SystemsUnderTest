"""What the tracker needs from a code host, in one provider-neutral shape.

A host turns its own API into normalized snapshots; the tracker diffs snapshots into events, so a new provider
(Azure DevOps, Bitbucket) only has to fill these in:

pull request  number, title, body, state (open|closed|merged), draft, author, head_ref, head_sha, base_ref,
              merge_commit_sha, labels, url, created_at, updated_at, closed_at, merged_at
issue         number, title, body, state (open|closed), author, labels, url, created_at, updated_at, closed_at
release       id, tag, name, prerelease, target, author, url, created_at, published_at

Times are ISO-8601 UTC strings ("2026-11-27T15:16:22Z"). None from a listing means the host has no such thing.
"""

from __future__ import annotations

import subprocess
from typing import Any

from repo_tracker.gitmirror import CLONE_REFSPECS, REFSPECS

Snapshot = dict[str, Any]


class HostError(RuntimeError):
    pass


class RateLimited(HostError):
    pass


class Host:
    """A git-only host: a remote to mirror and nothing else."""

    provider = "git"
    refspecs: tuple[str, ...] = REFSPECS

    def __init__(self, clone_url: str, token: str = "") -> None:
        self.clone_url = clone_url
        self.token = token

    def default_branch(self) -> str | None:
        """None: ask the git remote instead."""
        return None

    def pulls(self, since: str | None) -> list[Snapshot] | None:
        """Pull requests updated at or after since (all of them when since is None)."""
        return None

    def issues(self, since: str | None) -> list[Snapshot] | None:
        """Issues (not pull requests) updated at or after since (all of them when since is None)."""
        return None

    def releases(self) -> list[Snapshot] | None:
        """Every published release (drafts left out)."""
        return None

    def close(self) -> None:
        return None


class CloneHost(Host):
    """A local working copy: mirror its origin's branches (see repos.py, clone:)."""

    provider = "clone"
    refspecs = CLONE_REFSPECS

    def default_branch(self) -> str | None:
        """origin/HEAD of the working copy, e.g. "main" (None: ask git for the checked-out branch instead)."""
        proc = subprocess.run(["git", "-C", self.clone_url, "symbolic-ref", "--quiet", "--short",
                               "refs/remotes/origin/HEAD"], capture_output=True, text=True, check=False)
        name = proc.stdout.strip()
        return name.split("/", 1)[1] if proc.returncode == 0 and "/" in name else None
