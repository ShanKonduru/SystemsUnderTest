"""Single-writer lock for a tool server's SQLite system of record (SOP S11: tools: single).

with single_writer(db_path):   # takes <db>.lock exclusively; a second tool server on the same volume fails fast
    serve()
"""

from __future__ import annotations

import errno
import importlib
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger(__name__)
# errors that mean "another process holds the lock"; anything else means the filesystem cannot lock
HELD = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, getattr(errno, "EDEADLOCK", errno.EDEADLK)}


class SingleWriterError(RuntimeError):
    pass


def _lock(fd: int) -> None:
    if os.name == "nt":
        msvcrt = importlib.import_module("msvcrt")   # via importlib: mypy on Linux has no msvcrt stubs

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:  # pragma: no cover - exercised on Linux CI
        fcntl = importlib.import_module("fcntl")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fd: int) -> None:
    if os.name == "nt":
        msvcrt = importlib.import_module("msvcrt")   # via importlib: mypy on Linux has no msvcrt stubs

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:  # pragma: no cover - exercised on Linux CI
        fcntl = importlib.import_module("fcntl")
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def single_writer(db_path: str | Path) -> Iterator[Path]:
    lock_path = Path(str(db_path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    locked = False
    try:
        try:
            _lock(fd)
            locked = True
        except OSError as exc:
            if exc.errno in HELD:
                raise SingleWriterError(
                    f"another tool server already writes {db_path} (lock {lock_path}); run one tool server per "
                    "database and scale the agent tier instead") from exc
            # e.g. a bind mount that does not support locks: run, but say the guard is off
            log.warning("cannot lock %s (%s); single-writer guard is off", lock_path, exc)
        try:
            yield lock_path
        finally:
            if locked:
                _unlock(fd)
    finally:
        os.close(fd)
