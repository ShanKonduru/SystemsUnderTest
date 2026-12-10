from __future__ import annotations

import base64
import subprocess

import pytest

from repo_tracker.gitmirror import GitError, Mirror


@pytest.fixture
def mirror(tmp_path, upstream) -> Mirror:
    return Mirror(tmp_path / "mirror.git", str(upstream.bare), timeout=60)


def test_fetch_refs_and_default_branch(mirror, upstream):
    root = upstream.commit("Root", {"a.txt": "a"})
    upstream.git("tag", "light")
    upstream.git("tag", "-a", "v1", "-m", "release one")
    tree = upstream.git("rev-parse", "HEAD^{tree}")
    upstream.git("tag", "treetag", tree)                     # not a commit: left out
    upstream.git("checkout", "--quiet", "-b", "feature/x")
    upstream.commit("Feature", {"b.txt": "b"})
    upstream.git("checkout", "--quiet", "main")
    upstream.publish()

    mirror.fetch()
    refs = mirror.refs()
    assert set(refs) == {"refs/heads/main", "refs/heads/feature/x", "refs/tags/light", "refs/tags/v1"}
    assert refs["refs/heads/main"] == root and refs["refs/tags/light"] == root
    assert refs["refs/tags/v1"] != root                      # an annotated tag's own object
    assert mirror.default_branch() == "main"
    assert mirror.has_commit(root) and not mirror.has_commit("0" * 40)

    upstream.git("branch", "-D", "feature/x")
    upstream.git("tag", "-d", "light")
    upstream.publish()
    mirror.fetch()                                           # second fetch prunes
    assert set(mirror.refs()) == {"refs/heads/main", "refs/tags/v1"}


def test_rev_list_and_commit_details(mirror, upstream):
    c1 = upstream.commit("One", {"src/app.py": "print(1)\n"})
    upstream.git("checkout", "--quiet", "-b", "topic")
    upstream.git("mv", "src/app.py", "src/main.py")
    c2 = upstream.commit("Rename app\n\nlonger body", {})
    upstream.git("checkout", "--quiet", "main")
    c3 = upstream.commit("Three", {"README.md": "hi"})
    upstream.git("merge", "--quiet", "--no-ff", "-m", "Merge topic", "topic")
    merge = upstream.head()
    upstream.publish()
    mirror.fetch()

    assert mirror.rev_list([], []) == []
    everything = mirror.rev_list([merge], [])
    assert everything[0] == c1 and everything[-1] == merge and set(everything) == {c1, c2, c3, merge}
    assert mirror.rev_list([merge], [c3]) in ([c2, merge],)
    assert mirror.rev_list([merge], [], limit=1) == [merge]
    assert mirror.is_ancestor(c1, merge) and not mirror.is_ancestor(merge, c1)

    details = {d["sha"]: d for d in mirror.commits([c1, c2, merge])}
    assert details[c1]["files"] == [{"status": "A", "path": "src/app.py"}] and details[c1]["parents"] == []
    assert details[c2]["subject"] == "Rename app" and details[c2]["message"] == "Rename app\n\nlonger body"
    assert details[c2]["files"] == [{"status": "R", "path": "src/main.py", "from": "src/app.py"}]
    assert details[merge]["parents"] == [c3, c2] and details[merge]["files"] == []
    assert details[c1]["author"] == {"name": "Dana Park", "email": "dana@harbor.test"}
    assert details[c1]["committed_at"].endswith("+05:30")


def test_token_goes_in_a_header_and_never_in_errors(tmp_path):
    m = Mirror(tmp_path / "m.git", "https://github.com/acme/widgets.git", token="s3cret")
    env = m._env()
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    assert env["GIT_CONFIG_VALUE_0"] == "AUTHORIZATION: basic " + base64.b64encode(b"x-access-token:s3cret").decode()
    assert "GIT_CONFIG_COUNT" not in Mirror(tmp_path / "n.git", str(tmp_path / "local"), token="s3cret")._env()

    bad = Mirror(tmp_path / "bad.git", str(tmp_path / "s3cret" / "missing.git"), token="s3cret")
    with pytest.raises(GitError) as err:
        bad.fetch()
    assert "s3cret" not in str(err.value) and "***" in str(err.value)


def test_timeout_is_a_git_error(tmp_path, monkeypatch):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)

    monkeypatch.setattr(subprocess, "run", slow)
    with pytest.raises(GitError, match="timed out"):
        Mirror(tmp_path / "m.git", "x", timeout=1).refs()


def test_default_branch_of_an_empty_remote(tmp_path):
    subprocess.run(["git", "init", "--quiet", "--bare", str(tmp_path / "empty.git")], check=True)
    m = Mirror(tmp_path / "m.git", str(tmp_path / "empty.git"))
    m.fetch()
    assert m.refs() == {}
    assert m.default_branch() is None
