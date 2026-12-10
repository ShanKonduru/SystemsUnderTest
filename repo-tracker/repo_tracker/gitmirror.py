"""A bare mirror of one remote's branches and tags, read with the git command line.

Only refs/heads/* and refs/tags/* are fetched (a plain --mirror would also pull GitHub's refs/pull/*). A token is
passed as an HTTP header through GIT_CONFIG_* variables, so it never lands in a command line, a config file or
an error message.
"""

from __future__ import annotations

import base64
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REFSPECS = ("+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
_RS, _US = "\x1e", "\x1f"
# hash, parents, author, author email, author date, committer, committer email, committer date, message
_LOG_FORMAT = _RS + _US.join(("%H", "%P", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%B")) + _US


class GitError(RuntimeError):
    pass


@dataclass
class Mirror:
    path: Path
    url: str
    token: str = ""
    timeout: float = 900

    def _env(self) -> dict[str, str]:
        # never prompt: no terminal, no askpass, no credential-manager window
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "GCM_INTERACTIVE": "never",
               "LC_ALL": "C"}
        if self.token and self.url.startswith("https://"):
            basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
            host = "/".join(self.url.split("/", 3)[:3]) + "/"
            env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{host}.extraheader",
                    "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}
        return env

    def _git(self, *args: str, stdin: str | None = None, ok: tuple[int, ...] = (0,),
             bare: bool = True) -> subprocess.CompletedProcess[str]:
        cmd = ["git", "-c", "core.quotePath=false", "-c", "credential.helper="]
        if bare:
            cmd += ["--git-dir", str(self.path)]
        try:
            proc = subprocess.run([*cmd, *args], input=stdin, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", env=self._env(), timeout=self.timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"git {args[0]} timed out after {self.timeout:g}s") from exc
        if proc.returncode not in ok:
            message = (proc.stderr or proc.stdout).strip()
            if self.token:
                message = message.replace(self.token, "***")
            raise GitError(f"git {args[0]} failed ({proc.returncode}): {message}")
        return proc

    # ------------------------------------------------------------------ remote
    def fetch(self) -> None:
        if not (self.path / "HEAD").exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._git("init", "--bare", "--quiet", str(self.path), bare=False)
        self._git("fetch", "--quiet", "--prune", "--prune-tags", "--force", "--no-write-fetch-head",
                  self.url, *REFSPECS)

    def default_branch(self) -> str | None:
        """The remote's HEAD branch, e.g. "main"."""
        out = self._git("ls-remote", "--symref", self.url, "HEAD").stdout
        for line in out.splitlines():
            if line.startswith("ref: refs/heads/") and line.endswith("\tHEAD"):
                return line[len("ref: refs/heads/"):-len("\tHEAD")]
        return None

    # ------------------------------------------------------------------ local reads
    def refs(self) -> dict[str, str]:
        """Branch and tag tips: ref -> object id (an annotated tag's own id). Tags of non-commits are left out."""
        out = self._git("for-each-ref", "--format=%(refname)%00%(objectname)%00%(objecttype)%00%(*objecttype)",
                        "refs/heads", "refs/tags").stdout
        refs: dict[str, str] = {}
        for line in out.splitlines():
            ref, sha, kind, peeled = line.split("\0")
            if "commit" in (kind, peeled):
                refs[ref] = sha
        return refs

    def has_commit(self, sha: str) -> bool:
        return self._git("cat-file", "-e", f"{sha}^{{commit}}", ok=(0, 1, 128)).returncode == 0

    def is_ancestor(self, older: str, newer: str) -> bool:
        return self._git("merge-base", "--is-ancestor", older, newer, ok=(0, 1)).returncode == 0

    def rev_list(self, include: list[str], exclude: list[str], limit: int = 0) -> list[str]:
        """Commits reachable from include and not from exclude, oldest first; limit keeps the newest ones."""
        if not include:
            return []
        args = ["rev-list", "--topo-order", "--stdin"]
        if limit:
            args.append(f"--max-count={limit}")
        stdin = "\n".join([*include, "--not", *exclude]) + "\n"
        return list(reversed(self._git(*args, stdin=stdin).stdout.split()))

    def commits(self, shas: list[str]) -> list[dict[str, Any]]:
        """Details of each commit, in the order given: authors, dates, message and the files it changed."""
        out: list[dict[str, Any]] = []
        for start in range(0, len(shas), 500):
            chunk = shas[start:start + 500]
            text = self._git("log", "--no-walk=unsorted", "--stdin", f"--format={_LOG_FORMAT}", "--name-status",
                             "-M", stdin="\n".join(chunk) + "\n").stdout
            out += [_parse_commit(record) for record in text.split(_RS)[1:]]
        return out


def _parse_commit(record: str) -> dict[str, Any]:
    fields = record.split(_US)
    sha, parents, an, ae, ad, cn, ce, cd, message = fields[:9]
    files = []
    for line in fields[9].strip().splitlines():
        status, *paths = line.split("\t")
        if not paths:
            continue
        entry = {"status": status[0], "path": paths[-1]}
        if len(paths) > 1:
            entry["from"] = paths[0]
        files.append(entry)
    message = message.strip()
    return {"sha": sha, "parents": parents.split(), "author": {"name": an, "email": ae}, "authored_at": ad,
            "committer": {"name": cn, "email": ce}, "committed_at": cd, "subject": message.split("\n", 1)[0],
            "message": message, "files": files}
