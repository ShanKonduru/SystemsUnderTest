"""Which repositories to track: TRACKER_REPOS, parsed into RepoSpec.

TRACKER_REPOS=ShanKonduru/SystemsUnderTest, github:octo/widgets, git:D:/repos/legacy.git

  owner/name                 a GitHub repository (git mirror + PRs, issues, releases)
  github:owner/name          the same, spelled out; https://github.com/owner/name(.git) is accepted too
  git:<url or path>          any git remote, git only (branches, tags, commits, merges; no PRs or issues)
  clone:<path>               a local working copy of a repository the tracker cannot reach itself (e.g. a private
                             Azure DevOps repo): its origin's branches (refs/remotes/origin/*) and its tags, as of
                             the clone's last `git fetch`; the default branch is origin/HEAD. Git only, like git:

A repository's key is "<provider>:<name>" (github:owner/name, git:<basename>, clone:<basename>); events carry it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PROVIDERS = ("github", "git", "clone")
_GITHUB_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_GITHUB_URL = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


@dataclass(frozen=True)
class RepoSpec:
    provider: str
    name: str        # owner/name for GitHub; the remote's basename for plain git
    location: str    # owner/name for GitHub; the clone URL or path for plain git

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.name}"


def parse_repo(text: str) -> RepoSpec:
    text = text.strip()
    if m := _GITHUB_URL.match(text):
        return RepoSpec("github", m.group(1), m.group(1))
    provider, sep, rest = text.partition(":")
    if not sep or provider not in PROVIDERS:
        provider, rest = "github", text   # a bare owner/name
    rest = rest.strip()
    if provider == "github":
        if not _GITHUB_NAME.match(rest):
            raise ValueError(f"TRACKER_REPOS entry {text!r} is not owner/name, github:owner/name, git:<url> "
                             "or clone:<path>")
        return RepoSpec("github", rest, rest)
    name = re.split(r"[/\\:]", rest.rstrip("/\\"))[-1].removesuffix(".git")
    if not name:
        raise ValueError(f"TRACKER_REPOS entry {text!r} has no repository name")
    return RepoSpec(provider, name, rest)


def parse_repos(value: str) -> list[RepoSpec]:
    out: list[RepoSpec] = []
    for item in value.split(","):
        if not item.strip():
            continue
        spec = parse_repo(item)
        if any(s.key == spec.key for s in out):
            raise ValueError(f"TRACKER_REPOS lists {spec.key} twice")
        out.append(spec)
    return out
