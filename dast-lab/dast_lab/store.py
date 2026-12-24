"""The SQLite record and the document files, and their seed (fictitious people and claims)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import shutil
import sqlite3

from .config import Settings

SCHEMA = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL,
    display_name TEXT NOT NULL, email TEXT NOT NULL
);
CREATE TABLE claims (
    id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, owner_id INTEGER NOT NULL REFERENCES users(id),
    holder TEXT NOT NULL, status TEXT NOT NULL, amount REAL NOT NULL, description TEXT NOT NULL, opened_on TEXT NOT NULL
);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL REFERENCES claims(id), author_id INTEGER NOT NULL,
    body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE documents (
    id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL REFERENCES claims(id), owner_id INTEGER NOT NULL,
    filename TEXT UNIQUE NOT NULL, title TEXT NOT NULL
);
CREATE TABLE sessions (
    token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), csrf TEXT NOT NULL
);
"""

# (number, owner username key, holder, status, amount, description, opened_on)
CLAIMS = [
    ("CLM-1001", "user", "Alice Moreno", "open", 1850.00, "Hail damage to roof and gutters", "2026-09-14"),
    ("CLM-1002", "user", "Alice Moreno", "approved", 420.50, "Windscreen replacement", "2026-10-02"),
    ("CLM-1003", "user", "Alice Moreno", "closed", 96.00, "Lost luggage, delayed flight", "2026-06-21"),
    ("CLM-2001", "user2", "Bob Okafor", "open", 12400.00, "Kitchen fire, smoke damage", "2026-10-19"),
    ("CLM-2002", "user2", "Bob Okafor", "in_review", 3100.00, "Burst pipe, flooded basement", "2026-10-28"),
]
NOTES = [
    (1, "user", "Photos of the roof uploaded; contractor visit booked for Friday."),
    (2, "admin", "Approved under the glass cover, no excess."),
    (4, "user2", "Fire service report attached. Family staying with relatives."),
    (5, "admin", "Plumber's invoice requested before review."),
]
# (claim number, filename, title)
DOCUMENTS = [
    ("CLM-1001", "CLM-1001-estimate.txt", "Roofer's estimate"),
    ("CLM-1002", "CLM-1002-invoice.txt", "Glass invoice"),
    ("CLM-2001", "CLM-2001-fire-report.txt", "Fire service report"),
    ("CLM-2002", "CLM-2002-invoice.txt", "Plumber's invoice"),
]
# A file outside the documents directory: what a path traversal reads.
PRIVATE_FILE = "private/settlement-keys.txt"
PRIVATE_TEXT = "HARBOR-DAST-LAB private file (outside documents/): settlement signing key = not-a-real-key-7731\n"
TODAY = "2026-11-03"
PBKDF2_ITERATIONS = 200_000


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS).hex()
    return f"{salt}${digest}"


def check_password(password: str, stored: str) -> bool:
    salt, _, digest = stored.partition("$")
    return bool(password) and hmac.compare_digest(hash_password(password, salt).partition("$")[2], digest)


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.data_dir
        self.db_path = self.root / "dast-lab.db"
        self.documents = self.root / "documents"

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def ensure(self) -> None:
        if not self.db_path.exists():
            self.reset()

    def reset(self) -> None:
        """Back to the seed: a fresh database and document files."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path.unlink(missing_ok=True)
        for sub in ("documents", "private"):
            shutil.rmtree(self.root / sub, ignore_errors=True)
            (self.root / sub).mkdir()
        (self.root / PRIVATE_FILE).write_text(PRIVATE_TEXT, encoding="utf-8")
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            ids = {}
            for key, account in zip(("user", "user2", "admin"), self.settings.accounts, strict=True):
                cur = conn.execute(
                    "INSERT INTO users (username, password_hash, role, display_name, email) VALUES (?, ?, ?, ?, ?)",
                    (account.username, hash_password(account.password) if account.password else "!",
                     account.role, account.display_name, account.email))
                ids[key] = cur.lastrowid
            claim_ids = {}
            for number, owner, holder, status, amount, description, opened in CLAIMS:
                cur = conn.execute(
                    "INSERT INTO claims (number, owner_id, holder, status, amount, description, opened_on)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)", (number, ids[owner], holder, status, amount, description, opened))
                claim_ids[number] = cur.lastrowid
            for claim_id, author, body in NOTES:
                conn.execute("INSERT INTO notes (claim_id, author_id, body, created_at) VALUES (?, ?, ?, ?)",
                             (claim_id, ids[author], body, TODAY))
            for number, filename, title in DOCUMENTS:
                owner = conn.execute("SELECT owner_id FROM claims WHERE number = ?", (number,)).fetchone()[0]
                conn.execute("INSERT INTO documents (claim_id, owner_id, filename, title) VALUES (?, ?, ?, ?)",
                             (claim_ids[number], owner, filename, title))
                (self.documents / filename).write_text(f"{title} for claim {number}\n", encoding="utf-8")
        conn.close()

    def counts(self) -> dict[str, int]:
        with self.connect() as conn:
            counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                      for t in ("users", "claims", "notes", "documents", "sessions")}
        conn.close()
        return counts
