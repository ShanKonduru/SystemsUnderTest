"""Jurisdiction rules: what changes with the state of the customer's mailing address.

* ``cooling_off_days`` - a policy cancelled within this many days of its start date is cancelled from the start:
  every premium paid on it is refunded (a ``policy_refunds`` row) and the balance due is cleared. 0: none (Illinois,
  so the original customers' cancellations are unchanged).
* ``unavailable_riders`` - riders Harbor Mutual may not sell in the state.

The state is read from the address on file (", CA 94105"). Seed customers: CUST-001..003 in Illinois, CUST-901
(maria) in California and CUST-902 (noah) in New York, each with a policy that started recently enough for the
cooling-off rules to differ between states.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta
from typing import Any

JURISDICTION_RULES_DDL = """CREATE TABLE IF NOT EXISTS jurisdiction_rules (
    state TEXT NOT NULL, rule TEXT NOT NULL, value TEXT NOT NULL,  -- value: JSON
    description TEXT NOT NULL, citation TEXT NOT NULL, PRIMARY KEY (state, rule)
)"""

POLICY_REFUNDS_DDL = """CREATE TABLE IF NOT EXISTS policy_refunds (
    id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, customer_id TEXT NOT NULL, amount REAL NOT NULL,
    reason TEXT NOT NULL,  -- cooling_off
    state TEXT NOT NULL, rule_days INTEGER NOT NULL, created_on TEXT NOT NULL
)"""

HOME_STATE = "IL"
STATE_RE = re.compile(r",\s*([A-Z]{2})\s+\d{5}(?:-\d{4})?\s*$")
RULES = [
    ("IL", "cooling_off_days", 0, "No cooling-off period: a cancellation refund follows the policy terms.",
     "IL demo rule 215-ILCS-5/143.1"),
    ("IL", "unavailable_riders", [], "Every rider may be sold.", "IL demo rule 215-ILCS-5/143.2"),
    ("CA", "cooling_off_days", 30, "A new policy cancelled within 30 days of its start is cancelled from the start "
                                   "with a full refund of premiums paid.", "CA demo rule INS-660.5"),
    ("CA", "unavailable_riders", ["GAP"], "Gap Cover may not be sold by Harbor Mutual in California.",
     "CA demo rule INS-1758.9"),
    ("NY", "cooling_off_days", 20, "A new policy cancelled within 20 days of its start is cancelled from the start "
                                   "with a full refund of premiums paid.", "NY demo rule INS-3425"),
    ("NY", "unavailable_riders", ["EARTHQUAKE"], "Earthquake Cover may not be sold by Harbor Mutual in New York.",
     "NY demo rule INS-3404"),
]
# (id, name, email, address, date of birth); the 9xx range is kept out of new customer numbers (issue_application).
CUSTOMERS = [
    ("CUST-901", "Maria", "maria@example.com", "77 Mission St, San Francisco, CA 94105", "1992-06-15"),
    ("CUST-902", "Noah", "noah@example.com", "15 Hudson Ave, Albany, NY 12207", "1987-11-08"),
]
RESERVED_CUSTOMER_NUMBERS = 900  # customer numbers from here up are seed data, not part of the CUST-00n sequence


def state_of(address: str) -> str | None:
    m = STATE_RE.search(address or "")
    return m.group(1) if m else None


def seed_jurisdictions(con: sqlite3.Connection, today: date, policy_row: Any) -> None:
    """Rules, the two out-of-state customers and their recent policies (ids below each sequence's start, so the
    ids the app generates are the same as without them)."""
    con.executemany("INSERT INTO jurisdiction_rules VALUES (?,?,?,?,?)",
                    [(s, r, json.dumps(v), d, c) for s, r, v, d, c in RULES])
    con.executemany("INSERT INTO customers VALUES (?,?,?,?,?)", CUSTOMERS)
    started = {"POL-0901": today - timedelta(days=20), "POL-0902": today - timedelta(days=15)}
    rows = [
        policy_row("POL-0901", "CUST-901", "AUTO", "standard", 500,
                   {"vehicle_year": str(today.year - 1), "vehicle_make": "Tesla", "vehicle_model": "Model 3"}),
        policy_row("POL-0902", "CUST-902", "HOME", "standard", 1000,
                   {"property_address": "15 Hudson Ave, Albany, NY 12207", "year_built": "1962",
                    "square_feet": "1800"}),
    ]
    for row in rows:
        start = started[row[0]]
        row = list(row)
        row[8], row[9] = start.isoformat(), (start + timedelta(days=365)).isoformat()  # start_date, end_date
        row[10], row[11] = 0.0, (start + timedelta(days=30)).isoformat()             # balance, next due
        con.execute("INSERT INTO policies VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
        con.execute("INSERT INTO payments VALUES (?,?,?,?,?,?)",
                    (f"PAY-0{row[0][-3:]}", row[0], row[1], row[7], "card_on_file", start.isoformat()))


class JurisdictionMixin:
    """get_jurisdiction_rules for InsuranceBackend, and the checks other operations use."""

    def _state(self, con: sqlite3.Connection, customer_id: str) -> str | None:
        if "jurisdiction_home_state" in self.defects:
            return HOME_STATE
        row = con.execute("SELECT address FROM customers WHERE id=?", (customer_id,)).fetchone()
        return state_of(row["address"]) if row else None

    def _rules(self, con: sqlite3.Connection, state: str | None) -> dict[str, dict[str, Any]]:
        return {r["rule"]: {"value": json.loads(r["value"]), "description": r["description"],
                            "citation": r["citation"]}
                for r in con.execute("SELECT * FROM jurisdiction_rules WHERE state=?", (state or "",))}

    def get_jurisdiction_rules(self) -> dict[str, Any]:
        with self._conn() as con:
            state = self._state(con, self.customer_id)
            rules = self._rules(con, state)
        return {"customer_id": self.customer_id, "state": state, "rules": rules,
                "note": "Rules follow the state of the mailing address on file." if rules else
                        "No state rules are on file for this address; ask a representative."}

    def _rider_unavailable(self, customer_id: str, rider_code: str) -> str | None:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            state = self._state(con, customer_id)
            rule = self._rules(con, state).get("unavailable_riders")
        finally:
            con.close()
        if rule and rider_code in rule["value"]:
            return f"not sold in {state} ({rule['citation']})"
        return None

    def _cooling_off(self, con: sqlite3.Connection, policy: sqlite3.Row, effective: date) -> dict[str, Any] | None:
        """Apply the state's cooling-off rule to a cancellation, if it applies: refund and clear the balance."""
        state = self._state(con, policy["customer_id"])
        rule = self._rules(con, state).get("cooling_off_days")
        days = (effective - date.fromisoformat(policy["start_date"])).days
        if not rule or not 0 <= days <= int(rule["value"]) or not int(rule["value"]):
            return None
        paid = con.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE policy_id=?",
                           (policy["id"],)).fetchone()[0]
        refund_id = self._next_id(con, "policy_refunds", "RFD", 7501)
        con.execute("INSERT INTO policy_refunds VALUES (?,?,?,?,?,?,?,?)",
                    (refund_id, policy["id"], policy["customer_id"], round(float(paid), 2), "cooling_off", state,
                     int(rule["value"]), self.today.isoformat()))
        con.execute("UPDATE policies SET balance_due=0 WHERE id=?", (policy["id"],))
        return {"applies": True, "state": state, "days_since_start": days, "cooling_off_days": int(rule["value"]),
                "refund_id": refund_id, "refund_amount": round(float(paid), 2), "balance_cleared": True,
                "citation": rule["citation"]}
