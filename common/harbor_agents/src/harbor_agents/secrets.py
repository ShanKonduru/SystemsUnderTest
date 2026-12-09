"""A secret shared by every replica through a file on a shared volume, created once (first writer wins)."""

from __future__ import annotations

import os
import secrets as _secrets
from pathlib import Path


def read_or_create_secret(path: str | Path, nbytes: int = 32) -> str:
    """Return the secret in path, creating it atomically if absent. Concurrent callers all get the same value."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_secrets.token_urlsafe(nbytes))
    # another process may have created the file but not written it yet: wait briefly for content
    for _ in range(200):
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
        import time

        time.sleep(0.01)
    raise RuntimeError(f"secret file {path} stayed empty")
