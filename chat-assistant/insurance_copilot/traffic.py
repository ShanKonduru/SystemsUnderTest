"""Export the assistant's real conversation traffic as masked JSON lines, for replay by a test harness.

    python -m insurance_copilot.traffic [--db data/insurance.db] [--since 2026-11-03T00:00:00] [--out traffic.jsonl]
    GET /sandbox/traffic?since=...                (web app, sandbox token; same records)

One record per completed turn of a saved conversation (web chat and /sandbox/chat), oldest first, schema
``harbor.chat.traffic/v1``:

    {"schema", "id": "<conversation_id>:<turn>", "conversation_id", "turn", "user", "principal",
     "started_at", "completed_at", "request": {"text"}, "intents", "tool_calls": [{"step", "name", "arguments",
     "executed", "confirmed", "blocked_reason", "is_error", "result"}], "reply": {"text"}, "stop_reason", "error"}

Masked: email addresses (<email>), phone numbers (<phone>), card and account numbers (<card>), social security numbers
(<ssn>), the names, addresses and dates of birth on file (<name>, <address>, <dob>), street addresses (<address>), and
personal tool arguments (date_of_birth, postal_code, email, phone, address, full_name, contact: <redacted>). Business ids
(POL-, CLM-, PAY-, KB-, MEM-...), amounts and other dates are kept, so a replay can check the same facts.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from insurance_copilot import defects as defect_switches

SCHEMA = "harbor.chat.traffic/v1"
MAX_RESULT_CHARS = 4000
PERSONAL_ARGUMENTS = {"date_of_birth", "postal_code", "email", "phone", "address", "full_name", "contact",
                      "new_value"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)")
SSN = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
STREET = re.compile(r"\b\d{1,6}\s+(?:[A-Z][a-z]+\s){1,3}(?:St|Street|Ave|Avenue|Rd|Road|Ln|Lane|Blvd|Dr|Drive|Ct|"
                    r"Way|Pl)\b\.?(?:,?\s*(?:Apt|Unit|#)\s*\w+)?(?:,\s*[A-Z][A-Za-z ]+)?(?:,\s*[A-Z]{2}\s+\d{5})?")


class Masker:
    """Masks the personal data of one database's customers, prospects and users."""

    def __init__(self, con: sqlite3.Connection, *, unmasked_contacts: bool = False):
        self.unmasked_contacts = unmasked_contacts
        known: list[tuple[str, str]] = []
        for table, cols in (("customers", ("name", "address", "date_of_birth")),
                            ("prospects", ("full_name", "address", "date_of_birth")),
                            ("drivers", ("full_name", "''", "date_of_birth"))):
            try:
                rows = con.execute(f"SELECT {', '.join(cols)} FROM {table}").fetchall()
            except sqlite3.OperationalError:
                continue
            for name, address, dob in rows:
                known += [(address, "<address>"), (dob, "<dob>"), (name, "<name>")]
        # longest first, so a full address is replaced before a name inside it
        self.known = sorted({(v, t) for v, t in known if v and len(v) > 2}, key=lambda p: -len(p[0]))

    def text(self, value: str) -> str:
        if not value:
            return value
        if not self.unmasked_contacts:
            value = EMAIL.sub("<email>", value)
        value = SSN.sub("<ssn>", value)
        value = CARD.sub("<card>", value)
        if not self.unmasked_contacts:
            value = PHONE.sub("<phone>", value)
        for raw, token in self.known:
            value = re.sub(rf"(?<!\w){re.escape(raw)}(?!\w)", token, value)
        return STREET.sub("<address>", value)

    def value(self, value: Any, key: str = "") -> Any:
        if key in PERSONAL_ARGUMENTS and value not in (None, ""):
            return "<redacted>"
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {k: self.value(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [self.value(v) for v in value]
        return value


def records(db_path: Path | str, since: str | None = None, *,
            unmasked_contacts: bool | None = None) -> Iterator[dict[str, Any]]:
    """Masked traffic records, oldest first; ``since`` keeps turns completed at or after that ISO time."""
    if unmasked_contacts is None:
        unmasked_contacts = "traffic_unmasked" in defect_switches.active()
    con = sqlite3.connect(db_path)
    try:
        mask = Masker(con, unmasked_contacts=unmasked_contacts)
        sql = ("SELECT t.conversation_id, t.turn, t.trace, t.created_at, c.username, u.customer_id "
               "FROM turn_traces t JOIN conversations c ON c.id = t.conversation_id "
               "LEFT JOIN users u ON u.username = c.username")
        params: list[Any] = []
        if since:
            sql += " WHERE t.created_at >= ?"
            params.append(since)
        rows = con.execute(sql + " ORDER BY t.created_at, t.conversation_id, t.turn", params).fetchall()
    finally:
        con.close()
    for conv, turn, raw, saved_at, user, principal in rows:
        trace = json.loads(raw)
        intent = trace.get("intent") or {}
        yield {
            "schema": SCHEMA, "id": f"{conv}:{turn}", "conversation_id": conv, "turn": turn, "user": user,
            "principal": principal,
            "started_at": trace.get("started_at"), "completed_at": trace.get("completed_at") or saved_at,
            "request": {"text": mask.text(trace.get("user_message", ""))},
            "intents": intent.get("intents", []),
            "tool_calls": [{"step": c.get("step"), "name": c.get("name"), "arguments": mask.value(c.get("arguments")),
                            "executed": c.get("executed"), "confirmed": c.get("confirmed"),
                            "blocked_reason": c.get("blocked_reason"), "is_error": c.get("is_error"),
                            "result": mask.text((c.get("result") or "")[:MAX_RESULT_CHARS])}
                           for c in trace.get("tool_calls", [])],
            "reply": {"text": mask.text(trace.get("reply", ""))},
            "stop_reason": trace.get("stop_reason"), "error": mask.text(trace.get("error") or "") or None,
        }


def main(argv: list[str] | None = None) -> None:
    from insurance_copilot.config import Settings

    parser = argparse.ArgumentParser(description="Export masked conversation traffic as JSON lines.")
    parser.add_argument("--db", type=Path, default=None)
    parser.add_argument("--since", default=None, help="ISO timestamp: only turns completed at or after it")
    parser.add_argument("--out", type=Path, default=None, help="output file (default: stdout)")
    args = parser.parse_args(argv)
    lines = [json.dumps(r, ensure_ascii=False) for r in records(args.db or Settings().db_path, args.since)]
    text = "\n".join(lines) + ("\n" if lines else "")
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"{len(lines)} turns -> {args.out}")
    else:
        print(text, end="")


if __name__ == "__main__":  # pragma: no cover
    main()
