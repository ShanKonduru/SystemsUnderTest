"""Settings from the environment (DAST_*), and which seeded vulnerabilities are open."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Every seeded vulnerability, by the name DAST_VULNS uses. expected_findings.yaml lists its entries under these.
VULNS = (
    "sqli",            # claim search builds its SQL from the search text
    "xss_reflected",   # claim search echoes the search text unescaped
    "xss_stored",      # claim notes are rendered unescaped
    "idor",            # claims and documents are served without checking their owner
    "admin_access",    # admin pages and API answer any signed-in user
    "csrf",            # state-changing forms carry no anti-CSRF token
    "headers",         # no CSP, X-Frame-Options, nosniff, Permissions-Policy, isolation or cache headers
    "open_redirect",   # login follows any ?next= URL
    "path_traversal",  # document download joins ?file= to the documents directory
    "cookie_flags",    # the session cookie has no SameSite attribute
)


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def parse_vulns(fixed: bool, spec: str | None) -> frozenset[str]:
    """DAST_FIXED closes everything; otherwise DAST_VULNS names the open ones ("all" or unset = all, "none")."""
    if fixed:
        return frozenset()
    spec = (spec or "all").strip().lower()
    if spec == "all":
        return frozenset(VULNS)
    if spec == "none":
        return frozenset()
    names = {n.strip() for n in spec.split(",") if n.strip()}
    unknown = sorted(names - set(VULNS))
    if unknown:
        raise ValueError(f"unknown DAST_VULNS: {', '.join(unknown)} (known: {', '.join(VULNS)})")
    return frozenset(names)


@dataclass(frozen=True)
class Account:
    username: str
    password: str
    role: str
    display_name: str
    email: str


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    vulns: frozenset[str]
    accounts: tuple[Account, ...]
    sandbox_token: str = ""

    @property
    def fixed(self) -> bool:
        return not self.vulns

    def open(self, vuln: str) -> bool:
        return vuln in self.vulns

    @classmethod
    def from_env(cls) -> Settings:
        def account(prefix: str, default_user: str, role: str, name: str) -> Account:
            username = os.environ.get(f"{prefix}_USERNAME", "").strip() or default_user
            return Account(username, os.environ.get(f"{prefix}_PASSWORD", ""), role, name,
                           f"{username}@harbor-mutual.example")

        return cls(
            data_dir=Path(os.environ.get("DAST_DATA", "data")),
            vulns=parse_vulns(_flag("DAST_FIXED"), os.environ.get("DAST_VULNS")),
            accounts=(
                account("DAST_USER", "alice", "user", "Alice Moreno"),
                account("DAST_USER2", "bob", "user", "Bob Okafor"),
                account("DAST_ADMIN", "admin", "admin", "Dana Whitfield"),
            ),
            sandbox_token=os.environ.get("DAST_SANDBOX_TOKEN", ""),
        )
