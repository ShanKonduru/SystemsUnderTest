import importlib
import threading

import pytest

from harbor_agents import SingleWriterError, read_or_create_secret, single_writer
from harbor_agents import secrets as secrets_mod


def test_single_writer_excludes_second_holder(tmp_path):
    db = tmp_path / "data" / "claims.db"
    with single_writer(db) as lock_path:
        assert lock_path.name == "claims.db.lock"
        with pytest.raises(SingleWriterError, match="another tool server already writes"), single_writer(db):
            pass
    with single_writer(db):          # released: can be taken again
        pass


def test_secret_created_once_and_shared(tmp_path):
    path = tmp_path / "keys" / ".signing_key"
    results = []
    threads = [threading.Thread(target=lambda: results.append(read_or_create_secret(path))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(results)) == 1 and len(results[0]) >= 40
    assert read_or_create_secret(path) == results[0]


def test_secret_file_that_stays_empty(tmp_path, monkeypatch):
    path = tmp_path / "empty"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr("time.sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="stayed empty"):
        read_or_create_secret(path)
    assert secrets_mod is not None


def test_unlockable_filesystem_runs_without_guard(tmp_path, monkeypatch, caplog):
    import errno

    lock_mod = importlib.import_module("harbor_agents.lock")

    def no_locks(fd):
        raise OSError(errno.ENOLCK, "no locks available")

    monkeypatch.setattr(lock_mod, "_lock", no_locks)
    with single_writer(tmp_path / "x.db"):
        pass
    assert "single-writer guard is off" in caplog.text
