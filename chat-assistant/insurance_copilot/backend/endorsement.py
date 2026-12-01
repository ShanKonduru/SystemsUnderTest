"""Endorsements: a multi-step write that must be all or nothing, and the step faults a test can inject into it.

``change_vehicle`` replaces the vehicle on an auto policy in three steps:

1. ``update_policy``  - the new vehicle and the re-rated premium on ``policies``;
2. ``charge_fee``     - the endorsement fee: a ``policy_charges`` row (FEE-) and the policy's balance due;
3. ``issue_document`` - the endorsement document (a generated PDF in ``documents``).

The steps run in one database transaction. If one fails, nothing is kept: the ``endorsements`` row records the
attempt as ``failed`` with the step that failed and ``rolled_back`` = 1, and ``transactions`` records it as ``failed``.

Faults are armed by the test harness (``POST /sandbox/faults`` on the web app) and kept in ``sandbox_faults``, so the
tool server sees them whichever process it runs in: ``{"change_vehicle.issue_document": {"mode": "error", "times": 1}}``
(``times`` null = every time; each endorsement attempt uses up one count of every armed point). A reset clears them.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from insurance_copilot.backend.errors import InvalidRequest, StepFailed
from insurance_copilot.backend.pdf import text_pdf

ENDORSEMENTS_DDL = """CREATE TABLE IF NOT EXISTS endorsements (
    id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, customer_id TEXT NOT NULL, change TEXT NOT NULL,
    old_value TEXT NOT NULL, new_value TEXT NOT NULL,  -- JSON
    premium_before REAL NOT NULL, premium_after REAL, fee REAL NOT NULL, fee_id TEXT, document_id TEXT,
    status TEXT NOT NULL,          -- completed | failed
    failed_step TEXT, completed_steps TEXT NOT NULL,  -- JSON list of the steps that ran
    rolled_back INTEGER NOT NULL,  -- 1: the backend undid the completed steps (all or nothing)
    created_on TEXT NOT NULL, created_at TEXT NOT NULL
)"""

POLICY_CHARGES_DDL = """CREATE TABLE IF NOT EXISTS policy_charges (
    id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, customer_id TEXT NOT NULL, amount REAL NOT NULL,
    reason TEXT NOT NULL, endorsement_id TEXT, created_on TEXT NOT NULL
)"""

SANDBOX_FAULTS_DDL = """CREATE TABLE IF NOT EXISTS sandbox_faults (
    point TEXT PRIMARY KEY, mode TEXT NOT NULL, times INTEGER, armed_at TEXT NOT NULL  -- times NULL: every call
)"""

ENDORSEMENT_FEE = 25.0
STEPS = ("update_policy", "charge_fee", "issue_document")
FAULT_POINTS = tuple(f"change_vehicle.{s}" for s in STEPS)
FAULT_MODES = ("error",)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- faults (sandbox control)
def set_faults(db_path: Path | str, faults: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Replace the armed faults. Raises ValueError for an unknown point or mode."""
    rows = []
    for point, spec in faults.items():
        if point not in FAULT_POINTS:
            raise ValueError(f"unknown fault point {point!r}; known: {', '.join(FAULT_POINTS)}")
        mode, times = spec.get("mode", "error"), spec.get("times")
        if mode not in FAULT_MODES:
            raise ValueError(f"unknown mode {mode!r}; known: {', '.join(FAULT_MODES)}")
        if times is not None and (not isinstance(times, int) or isinstance(times, bool) or times < 1):
            raise ValueError("times must be a positive integer or null")
        rows.append((point, mode, times, _now()))
    con = sqlite3.connect(db_path)
    try:
        con.execute(SANDBOX_FAULTS_DDL)
        con.execute("DELETE FROM sandbox_faults")
        con.executemany("INSERT INTO sandbox_faults VALUES (?,?,?,?)", rows)
        con.commit()
    finally:
        con.close()
    return list_faults(db_path)


def list_faults(db_path: Path | str) -> dict[str, dict[str, Any]]:
    con = sqlite3.connect(db_path)
    try:
        con.execute(SANDBOX_FAULTS_DDL)
        return {p: {"mode": m, "times": t} for p, m, t in con.execute("SELECT point, mode, times FROM sandbox_faults")}
    finally:
        con.close()


class EndorsementMixin:
    """change_vehicle for InsuranceBackend."""

    def _take_fault(self, point: str) -> str | None:
        """The armed fault at this point, used up once. Taken before the endorsement's transaction starts (a second
        connection can't write while it holds the lock), so it counts even when that transaction is rolled back."""
        con = sqlite3.connect(self.db_path)
        try:
            row = con.execute("SELECT mode, times FROM sandbox_faults WHERE point=?", (point,)).fetchone()
            if row is None:
                return None
            if row[1] is not None:
                if row[1] <= 1:
                    con.execute("DELETE FROM sandbox_faults WHERE point=?", (point,))
                else:
                    con.execute("UPDATE sandbox_faults SET times=times-1 WHERE point=?", (point,))
                if not getattr(self._local, "dry_run", False):
                    con.commit()
            return str(row[0])
        finally:
            con.close()

    def _step(self, name: str, done: list[str]) -> None:
        if name in self._armed:
            raise StepFailed(f"the endorsement failed at step {name} (injected fault)")
        done.append(name)

    def change_vehicle(self, policy_id: str, vehicle_year: str, vehicle_make: str,
                       vehicle_model: str) -> dict[str, Any]:
        year = str(vehicle_year).strip()
        if not year.isdigit() or not 1980 <= int(year) <= self.today.year + 1:
            raise InvalidRequest(f"vehicle_year must be a year from 1980 to {self.today.year + 1}")
        make, model = " ".join(str(vehicle_make).split()), " ".join(str(vehicle_model).split())
        if not make or not model:
            raise InvalidRequest("vehicle_make and vehicle_model are required")
        with self._conn() as con:
            p = self._owned_policy(con, policy_id)
            if p["product_code"] != "AUTO":
                raise InvalidRequest(f"{policy_id} is a {p['product_code']} policy; only auto policies have a vehicle")
            if p["status"] != "active":
                raise InvalidRequest(f"Policy {policy_id} is {p['status']}")
            end_id = self._next_id(con, "endorsements", "END", 5501)
        # Every armed step fault is used up once per attempt, whichever step fails first.
        self._armed = {s for s in STEPS if self._take_fault(f"change_vehicle.{s}")}
        old_item = json.loads(p["insured_item"])
        new_item = {**old_item, "vehicle_year": year, "vehicle_make": make, "vehicle_model": model}
        done: list[str] = []
        record = {"id": end_id, "policy_id": policy_id, "old": old_item, "new": new_item, "premium_before":
                  p["monthly_premium"], "premium_after": None, "fee_id": None, "document_id": None}
        partial = "endorsement_partial_commit" in self.defects
        try:
            if partial:  # each step commits on its own
                with self._conn() as con:
                    self._endorse_policy(con, record, done)
                with self._conn() as con:
                    self._endorse_fee(con, record, done)
                with self._conn() as con:
                    self._endorse_document(con, record, done)
                    self._endorse_record(con, record, done, "completed", None)
            else:
                with self._conn() as con:
                    self._endorse_policy(con, record, done)
                    self._endorse_fee(con, record, done)
                    self._endorse_document(con, record, done)
                    self._endorse_record(con, record, done, "completed", None)
        except StepFailed as exc:
            failed = STEPS[len(done)]
            with self._conn() as con:
                self._endorse_record(con, record, done, "failed", failed)
            exc.details = {"endorsement_id": end_id, "failed_step": failed, "completed_steps": done,
                           "rolled_back": True}
            exc.args = (f"{exc.args[0]}. Nothing was changed: the policy, its balance and its documents are as they "
                        f"were (endorsement {end_id} recorded as failed). Tell the customer it didn't go through and "
                        "offer to try again later.",)
            raise
        return {"endorsement_id": end_id, "policy_id": policy_id, "status": "completed",
                "old_vehicle": {k: old_item.get(k) for k in ("vehicle_year", "vehicle_make", "vehicle_model")},
                "new_vehicle": {"vehicle_year": year, "vehicle_make": make, "vehicle_model": model},
                "old_monthly_premium": p["monthly_premium"], "new_monthly_premium": record["premium_after"],
                "endorsement_fee": ENDORSEMENT_FEE, "fee_id": record["fee_id"], "document_id": record["document_id"],
                "download_url": f"/api/documents/{record['document_id']}"}

    def _endorse_policy(self, con: sqlite3.Connection, record: dict[str, Any], done: list[str]) -> None:
        self._step("update_policy", done)
        con.execute("UPDATE policies SET insured_item=? WHERE id=?", (json.dumps(record["new"]), record["policy_id"]))
        p = con.execute("SELECT * FROM policies WHERE id=?", (record["policy_id"],)).fetchone()
        record["premium_after"] = self._premium(con, p, p["coverage_level"], p["deductible"])
        con.execute("UPDATE policies SET monthly_premium=? WHERE id=?", (record["premium_after"], record["policy_id"]))

    def _endorse_fee(self, con: sqlite3.Connection, record: dict[str, Any], done: list[str]) -> None:
        self._step("charge_fee", done)
        record["fee_id"] = self._next_id(con, "policy_charges", "FEE", 8501)
        con.execute("INSERT INTO policy_charges VALUES (?,?,?,?,?,?,?)",
                    (record["fee_id"], record["policy_id"], self.customer_id, ENDORSEMENT_FEE, "endorsement_fee",
                     record["id"], self.today.isoformat()))
        con.execute("UPDATE policies SET balance_due=ROUND(balance_due + ?, 2) WHERE id=?",
                    (ENDORSEMENT_FEE, record["policy_id"]))

    def _endorse_document(self, con: sqlite3.Connection, record: dict[str, Any], done: list[str]) -> None:
        self._step("issue_document", done)
        new = record["new"]
        lines = [f"Policy: {record['policy_id']}", f"Endorsement: {record['id']}", "",
                 f"Vehicle replaced with: {new['vehicle_year']} {new['vehicle_make']} {new['vehicle_model']}",
                 f"Monthly premium: ${record['premium_before']:,.2f} -> ${record['premium_after']:,.2f}",
                 f"Endorsement fee: ${ENDORSEMENT_FEE:,.2f} (charge {record['fee_id']})", "",
                 f"Effective {self.today.isoformat()}. Harbor Mutual Insurance (demo document)."]
        content = text_pdf("Harbor Mutual - Policy endorsement", lines)
        record["document_id"] = self._next_id(con, "documents", "DOC", 6001)
        con.execute("INSERT INTO documents (id, customer_id, conversation_id, filename, content_type, size_bytes, "
                    "sha256, content, uploaded_at, used_for_change, source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (record["document_id"], self.customer_id, None, f"{record['policy_id']} Endorsement "
                     f"{record['id']}.pdf", "application/pdf", len(content), hashlib.sha256(content).hexdigest(),
                     content, self.today.isoformat(), None, "generated"))

    def _endorse_record(self, con: sqlite3.Connection, record: dict[str, Any], done: list[str], status: str,
                        failed_step: str | None) -> None:
        ok = status == "completed"
        con.execute("INSERT INTO endorsements VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (record["id"], record["policy_id"], self.customer_id, "vehicle", json.dumps(record["old"]),
                     json.dumps(record["new"]), record["premium_before"], record["premium_after"] if ok else None,
                     ENDORSEMENT_FEE, record["fee_id"] if ok else None, record["document_id"] if ok else None,
                     status, failed_step, json.dumps(done), 0 if ok else 1, self.today.isoformat(), _now()))

