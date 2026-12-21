"""Read-only queries on claims.db (section 5). The API never writes to the database."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

Row = dict[str, Any]

FINAL_STATUSES = ("ADJUDICATED", "REJECTED")
DAY_MS = 86_400_000


@dataclass(frozen=True)
class ClaimFilter:
    status: str | None = None
    payer: str | None = None
    received_from_ms: int | None = None   # inclusive
    received_to_ms: int | None = None     # exclusive
    q: str | None = None                  # claim_id / patient_id / correlation_id contains


def percentile(sorted_values: list[int], pct: float) -> int | None:
    """Nearest-rank percentile of an ascending list."""
    if not sorted_values:
        return None
    rank = max(1, -(-len(sorted_values) * pct // 100))  # ceil
    return sorted_values[int(rank) - 1]


class Store:
    def __init__(self, db_path: Path, busy_timeout_ms: int = 5000) -> None:
        self.db_path = db_path
        self.busy_timeout_ms = busy_timeout_ms

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if not self.db_path.is_file():
            raise FileNotFoundError(f"database not found: {self.db_path}")
        conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True,
                               timeout=self.busy_timeout_ms / 1000)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def query(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[Row]:
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Row | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        with self._conn() as c:
            row = c.execute(sql, params).fetchone()
            return None if row is None else row[0]

    def check(self) -> None:
        self.scalar("SELECT COUNT(*) FROM claims")

    # --- services -------------------------------------------------------------------------

    def heartbeats(self) -> dict[str, Row]:
        return {r["service_name"]: r for r in self.query("SELECT * FROM service_heartbeats")}

    # --- claims ---------------------------------------------------------------------------

    def claims(self, f: ClaimFilter, page: int, size: int) -> tuple[list[Row], int]:
        where: list[str] = []
        params: list[Any] = []
        if f.status:
            where.append("c.status = ?")
            params.append(f.status.upper())
        if f.payer:
            where.append("c.payer_code = ?")
            params.append(f.payer.upper())
        if f.received_from_ms is not None:
            where.append("c.received_utc >= ?")
            params.append(f.received_from_ms)
        if f.received_to_ms is not None:
            where.append("c.received_utc < ?")
            params.append(f.received_to_ms)
        if f.q:
            where.append("(instr(c.claim_id, ?) > 0 OR instr(c.patient_id, ?) > 0 OR instr(c.correlation_id, ?) > 0)")
            params += [f.q.upper(), f.q.upper(), f.q.lower()]
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        total = int(self.scalar("SELECT COUNT(*) FROM claims c" + clause, params))  # noqa: S608 -- values are bound parameters; table names come from code or the schema, never from input
        # paid_cents: the list's Paid column (section 9.2); null until the claim is adjudicated
        rows = self.query("SELECT c.*, a.paid_cents FROM claims c LEFT JOIN adjudications a USING (claim_id)" + clause  # noqa: S608 -- values are bound parameters; table names come from code or the schema, never from input
                          + " ORDER BY c.received_utc DESC, c.claim_id LIMIT ? OFFSET ?",
                          [*params, size, (page - 1) * size])
        return rows, total

    def claim(self, claim_id: str) -> Row | None:
        return self.one("SELECT * FROM claims WHERE claim_id = ?", (claim_id,))

    def adjudication(self, claim_id: str) -> Row | None:
        return self.one("SELECT * FROM adjudications WHERE claim_id = ?", (claim_id,))

    def events(self, claim_id: str) -> list[Row]:
        return self.query("SELECT * FROM claim_events WHERE claim_id = ? ORDER BY id", (claim_id,))

    # --- stats ------------------------------------------------------------------------------

    def stats(self, now_ms: int) -> Row:
        today_start = now_ms - now_ms % DAY_MS  # UTC midnight
        by_status_all = {r["status"]: r["n"] for r in
                         self.query("SELECT status, COUNT(*) AS n FROM claims GROUP BY status")}
        by_status_today = {r["status"]: r["n"] for r in self.query(
            "SELECT status, COUNT(*) AS n FROM claims WHERE received_utc >= ? GROUP BY status", (today_start,))}

        throughput = {}
        for minutes in (5, 15, 60):
            since = now_ms - minutes * 60_000
            n = int(self.scalar(
                "SELECT COUNT(*) FROM claims WHERE (status = 'ADJUDICATED' AND adjudicated_utc >= ?) "
                "OR (status = 'REJECTED' AND validated_utc >= ?)", (since, since)))
            throughput[f"last_{minutes}_min"] = {"completed": n, "per_minute": round(n / minutes, 2)}

        latencies = [int(r["ms"]) for r in self.query(
            "SELECT adjudicated_utc - received_utc AS ms FROM claims "
            "WHERE status = 'ADJUDICATED' AND adjudicated_utc IS NOT NULL ORDER BY ms")]
        latency = {
            "count": len(latencies),
            "avg_ms": round(sum(latencies) / len(latencies)) if latencies else None,
            "p95_ms": percentile(latencies, 95),
        }

        adjudicated = by_status_all.get("ADJUDICATED", 0)
        rejected = by_status_all.get("REJECTED", 0)
        by_code = {r["reject_code"]: r["n"] for r in self.query(
            "SELECT reject_code, COUNT(*) AS n FROM claims WHERE status = 'REJECTED' "
            "GROUP BY reject_code ORDER BY reject_code")}
        rejections = {
            "finished": adjudicated + rejected,
            "rejected": rejected,
            "rate": round(rejected / (adjudicated + rejected), 4) if adjudicated + rejected else 0.0,
            "by_code": by_code,
        }
        return {
            "generated_utc": now_ms,
            "by_status": {"all": by_status_all, "today": by_status_today},
            "throughput": throughput,
            "latency": latency,
            "rejections": rejections,
            "files": self.file_stats(today_start),
        }

    # --- files (section 6.4, step 13) -------------------------------------------------------------

    FILE_STATUSES: ClassVar[tuple[str, ...]] = ("PROCESSING", "ACCEPTED", "PARTIAL", "REJECTED")

    def has_ingest_tables(self) -> bool:
        """False on a database created before step 13 (Setup-Db.ps1 has not run since)."""
        n = self.scalar("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                        "AND name IN ('ingest_files', 'ingest_claims')")
        return int(n) == 2

    def files(self, status: str | None, q: str | None, page: int, size: int) -> tuple[list[Row], int]:
        where: list[str] = []
        params: list[Any] = []
        if status:
            where.append("status = ?")
            params.append(status.upper())
        if q:
            # name (as dropped or as stored), SHA-256 or ISA13; names are matched case-insensitively
            where.append("(instr(lower(original_name), ?) > 0 OR instr(lower(stored_name), ?) > 0 "
                         "OR instr(sha256, ?) > 0 OR instr(ifnull(interchange_control, ''), ?) > 0)")
            params += [q.lower(), q.lower(), q.lower(), q]
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        total = int(self.scalar("SELECT COUNT(*) FROM ingest_files" + clause, params))  # noqa: S608 -- values are bound parameters; table names come from code or the schema, never from input
        rows = self.query("SELECT * FROM ingest_files" + clause + " ORDER BY received_utc DESC, file_id DESC "  # noqa: S608 -- values are bound parameters; table names come from code or the schema, never from input
                          "LIMIT ? OFFSET ?", [*params, size, (page - 1) * size])
        return rows, total

    def file(self, file_id: int) -> Row | None:
        return self.one("SELECT * FROM ingest_files WHERE file_id = ?", (file_id,))

    def file_claims(self, file_id: int) -> list[Row]:
        """ingest_claims rows in file order, each with where its claim is in the pipeline now:
        pipeline_claim_id / claim_status / reject_code from the claims row with the same
        correlation ID (all null while Intake has not stored it, or when it was not sent).
        A claim Intake saw before, under another correlation ID (a resubmission), has no row
        of its own: it shows as not in the pipeline."""
        return self.query(
            "SELECT i.*, c.claim_id AS pipeline_claim_id, c.status AS claim_status, c.reject_code "
            "FROM ingest_claims i LEFT JOIN claims c ON c.correlation_id = i.correlation_id "
            "WHERE i.file_id = ? ORDER BY i.seq", (file_id,))

    def source_file(self, correlation_id: str) -> Row | None:
        """The 837 file a claim came from (section 5.2 ingest_claims), or None for a claim that
        came straight onto harbor.claims.intake."""
        if not self.has_ingest_tables():
            return None
        return self.one(
            "SELECT f.file_id, f.original_name, i.seq FROM ingest_claims i JOIN ingest_files f USING (file_id) "
            "WHERE i.correlation_id = ? ORDER BY f.file_id LIMIT 1", (correlation_id,))

    def file_stats(self, today_start_ms: int) -> Row:
        """Files by status (lower-case keys) plus "received", all time and since UTC midnight."""
        def counts(since: int | None) -> dict[str, int]:
            out = {"received": 0, **{s.lower(): 0 for s in self.FILE_STATUSES}}
            if not self.has_ingest_tables():
                return out
            sql = "SELECT status, COUNT(*) AS n FROM ingest_files"
            rows = self.query(sql + " GROUP BY status") if since is None else \
                self.query(sql + " WHERE received_utc >= ? GROUP BY status", (since,))
            for r in rows:
                out[r["status"].lower()] = r["n"]
                out["received"] += r["n"]
            return out
        return {"all": counts(None), "today": counts(today_start_ms)}

    # --- errors -------------------------------------------------------------------------------

    def errors(self, service: str | None, page: int, size: int) -> tuple[list[Row], int]:
        clause, params = ("", []) if not service else (" WHERE service = ?", [service])
        total = int(self.scalar("SELECT COUNT(*) FROM error_log" + clause, params))  # noqa: S608 -- values are bound parameters; table names come from code or the schema, never from input
        rows = self.query("SELECT * FROM error_log" + clause + " ORDER BY id DESC LIMIT ? OFFSET ?",  # noqa: S608 -- values are bound parameters; table names come from code or the schema, never from input
                          [*params, size, (page - 1) * size])
        return rows, total

    # --- reference data -------------------------------------------------------------------------

    REFERENCE: ClassVar[dict[str, str]] = {
        "patients": "SELECT * FROM patients ORDER BY patient_id",
        "providers": "SELECT * FROM providers ORDER BY npi",
        "plans": "SELECT * FROM payer_plans ORDER BY plan_code",
        "fees": "SELECT * FROM fee_schedule ORDER BY payer_code, cpt_code",
    }

    def reference(self, kind: str) -> list[Row]:
        return self.query(self.REFERENCE[kind])
