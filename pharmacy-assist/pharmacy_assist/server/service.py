"""PharmacyAssist's rules: sign-in, the station's readers, medicine search and guided dispensing.

Sign-in
  - Password: any seeded user with ``PHARMACY_PASSWORD``. Three wrong passwords lock that user name until a reset.
  - Fingerprint or badge: the twin reports what its reader read; the server identifies the user and posts a station
    event with a one-time ticket, which the client exchanges for a session (or uses to witness).
  - A disabled user cannot sign in, or witness, by any method.

Dispensing (one open dispense per user)
  1. Start: a medicine, one of its bins, a patient or nurse, a quantity of 1-10 that the bin holds. Technicians
     cannot dispense Schedule II.
  2. Controlled substances (CII, CIV) need a witness first: a different, active pharmacist (password, finger or
     badge).
  3. Open the cabinet, then the section, the drawer and the bin, in that order. Each step drives the twin.
  4. Confirm. For a controlled substance, the user also counts what is left in the bin (a blind count); a count
     that differs from the record is a discrepancy, recorded but not blocking. The twin takes the quantity from the
     open bin and closes and locks everything; the record's on-hand count goes down.
  Cancel at any point closes and locks the cabinet; nothing is dispensed.

Planted defects (``PHARMACY_DEFECTS``) all live in this module; see ``pharmacy_assist/defects.py``.
"""

from __future__ import annotations

import hmac
import secrets
import threading
from typing import Any

from pharmacy_assist import seed
from pharmacy_assist.config import ServerSettings
from pharmacy_assist.server.store import Store
from pharmacy_assist.server.twin_client import TwinClient, TwinOffline, TwinRefused

MAX_ATTEMPTS = 3
MAX_QUANTITY = 10
STEPS = ("cabinet", "section", "drawer", "bin")
OPEN_STATES = ("awaiting_witness", "open")
CABINET_DOWN = "The cabinet is not responding. Check the station and try again."


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class Service:
    def __init__(self, settings: ServerSettings, store: Store, twin: TwinClient) -> None:
        self.settings, self.store, self.twin = settings, store, twin
        self.defects = settings.defects
        self.users = {u.username: u for u in seed.USERS}
        self.by_fingerprint = {u.fingerprint: u for u in seed.USERS}
        self.by_badge = {u.badge: u for u in seed.USERS}
        self.medicines = {m.id: m for m in seed.MEDICINES}
        self.recipients = {r.id: r for r in seed.RECIPIENTS}
        self._lock = threading.RLock()

    def has(self, defect: str) -> bool:
        return defect in self.defects

    # ── sign-in ─────────────────────────────────────────────────────────────
    @staticmethod
    def user_view(user: seed.User) -> dict[str, Any]:
        return {"username": user.username, "full_name": user.full_name, "role": user.role}

    def _check_password(self, username: str, password: str) -> seed.User | None:
        user = self.users.get(username)
        if user is None or not hmac.compare_digest(password.encode(), self.settings.password.encode()):
            return None
        return user

    def sign_in_password(self, username: str, password: str) -> dict[str, Any]:
        username = (username or "").strip().lower()
        if not username or not password:
            raise ApiError(422, "Enter your user name and password.")
        with self.store.db() as db:
            row = db.execute("SELECT count FROM failures WHERE username = ?", (username,)).fetchone()
        failures = row[0] if row else 0
        if failures >= MAX_ATTEMPTS and not self.has("no_lockout"):
            raise ApiError(423, "This account is locked after 3 failed sign-ins. See your supervisor.")
        user = self._check_password(username, password)
        if user is None:
            with self.store.db() as db:
                db.execute("INSERT INTO failures VALUES (?, 1) ON CONFLICT(username) DO UPDATE SET count = count + 1",
                           (username,))
            self.store.log(username, "sign_in_failed", f"password, attempt {failures + 1} of {MAX_ATTEMPTS}")
            if failures + 1 >= MAX_ATTEMPTS and not self.has("no_lockout"):
                raise ApiError(423, "This account is locked after 3 failed sign-ins. See your supervisor.")
            raise ApiError(401, "Invalid user name or password.")
        if not user.active:
            self.store.log(username, "sign_in_failed", "password, account disabled")
            raise ApiError(403, "This account is disabled. See your supervisor.")
        with self.store.db() as db:
            db.execute("DELETE FROM failures WHERE username = ?", (username,))
        return self._open_session(user, "password")

    def sign_in_ticket(self, ticket: str) -> dict[str, Any]:
        user, method = self._use_ticket(ticket)
        return self._open_session(user, method)

    def _use_ticket(self, ticket: str) -> tuple[seed.User, str]:
        with self.store.db() as db:
            row = db.execute("SELECT * FROM tickets WHERE ticket = ? AND used = 0", (ticket or "",)).fetchone()
            if row is None:
                raise ApiError(401, "That scan has expired. Scan again.")
            db.execute("UPDATE tickets SET used = 1 WHERE ticket = ?", (ticket,))
        return self.users[row["username"]], row["method"]

    def _open_session(self, user: seed.User, method: str) -> dict[str, Any]:
        token = secrets.token_urlsafe(24)
        with self.store.db() as db:
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (token, user.username, method, self.store.now()))
        self.store.log(user.username, "sign_in", method)
        return {"token": token, "method": method, "user": self.user_view(user)}

    def session_user(self, token: str) -> seed.User:
        with self.store.db() as db:
            row = db.execute("SELECT username FROM sessions WHERE token = ?", (token or "",)).fetchone()
        if row is None:
            raise ApiError(401, "Sign in first.")
        return self.users[row["username"]]

    def sign_out(self, token: str) -> None:
        user = self.session_user(token)
        for d in self._open_dispenses(user.username):
            self.cancel(user, d["id"])
        with self.store.db() as db:
            db.execute("DELETE FROM sessions WHERE token = ?", (token,))
        self.store.log(user.username, "sign_out", "")

    # ── the station's readers, through the twin ─────────────────────────────
    def station(self, since: int) -> dict[str, Any]:
        """New station events after ``since``, after reading what the twin's readers reported."""
        with self._lock:
            status = "connected"
            try:
                self._sync_twin()
            except (TwinOffline, TwinRefused):
                status = "offline"
            return {"events": self.store.station_events(since), "last": self.store.last_station_event(), "twin": status}

    def _sync_twin(self) -> None:
        cursor = self.store.meta("twin_cursor")
        data = self.twin.events(max(cursor, 0))
        if cursor < 0:                       # first contact: what was read before the server started is stale
            self.store.set_meta("twin_cursor", data["last"])
            return
        if data["last"] < cursor:            # the twin was reset: its numbering started again
            data = self.twin.events(0)
        for event in data["events"]:
            self._identify(event["device"], event["value"])
        self.store.set_meta("twin_cursor", data["last"])

    def _identify(self, device: str, value: str) -> None:
        if device == "barcode":
            self.store.log("station", "barcode_scanned", value)
            self.store.add_station_event({"type": "barcode", "code": value})
            return
        method = "fingerprint" if device == "fingerprint" else "badge"
        user = (self.by_fingerprint if device == "fingerprint" else self.by_badge).get(value)
        if user is None:
            message = ("Fingerprint not recognised. Try again, tap your badge or use your password."
                       if method == "fingerprint" else "Badge not recognised. Use your fingerprint or password.")
            self.store.log("station", "identify_failed", f"{method} {value}: not enrolled")
            self.store.add_station_event({"type": "identify_failed", "method": method, "message": message})
            return
        if not user.active and not (method == "badge" and self.has("disabled_badge_accepted")):
            self.store.log(user.username, "identify_failed", f"{method}: account disabled")
            self.store.add_station_event({"type": "identify_failed", "method": method,
                                          "message": "This account is disabled. See your supervisor."})
            return
        ticket = secrets.token_urlsafe(16)
        with self.store.db() as db:
            db.execute("INSERT INTO tickets (ticket, username, method) VALUES (?, ?, ?)", (ticket, user.username, method))
        self.store.log(user.username, "identified", method)
        self.store.add_station_event({"type": "identified", "method": method, "ticket": ticket, **self.user_view(user)})

    # ── medicines ───────────────────────────────────────────────────────────
    def _shown_bin(self, bin_id: str) -> seed.Bin:
        """The bin the screen shows and the cabinet is told to open."""
        b = seed.Bin.parse(bin_id)
        if self.has("location_off_by_one"):
            return seed.Bin(b.cabinet, b.section, b.drawer, b.bin + 1)
        return b

    def location_view(self, bin_id: str) -> dict[str, Any]:
        shown = self._shown_bin(bin_id)
        return {"bin": bin_id, "cabinet": shown.cabinet, "section": shown.section, "drawer": shown.drawer,
                "bin_number": shown.bin, "label": shown.label, "on_hand": self.store.on_hand(bin_id)}

    def medicine_view(self, m: seed.Medicine) -> dict[str, Any]:
        locations = [self.location_view(b) for b, _ in m.stock]
        return {"id": m.id, "name": m.name, "strength": m.strength, "form": m.form, "display": m.display,
                "barcode": m.barcode, "schedule": m.schedule, "controlled": bool(m.schedule),
                "on_hand": sum(loc["on_hand"] for loc in locations), "locations": locations}

    def search(self, user: seed.User, query: str) -> list[dict[str, Any]]:
        query = (query or "").strip()
        if len(query) < 2:
            raise ApiError(422, "Type at least 2 letters of the medicine's name.")
        if self.has("search_case_sensitive"):
            found = [m for m in seed.MEDICINES if query in m.name]
        else:
            found = [m for m in seed.MEDICINES if query.lower() in m.display.lower()]
        self.store.log(user.username, "search", f"{query!r}: {len(found)} found")
        return [self.medicine_view(m) for m in found]

    def by_barcode(self, user: seed.User, code: str) -> dict[str, Any]:
        code = (code or "").strip()
        if self.has("barcode_leading_zero"):
            code = code.lstrip("0")
        for m in seed.MEDICINES:
            if m.barcode == code:
                self.store.log(user.username, "barcode_found", f"{code}: {m.display}")
                return self.medicine_view(m)
        self.store.log(user.username, "barcode_unknown", code)
        raise ApiError(404, f"No medicine has the barcode {code}.")

    def medicine(self, medicine_id: str) -> dict[str, Any]:
        m = self.medicines.get(medicine_id)
        if m is None:
            raise ApiError(404, f"No medicine {medicine_id}.")
        return self.medicine_view(m)

    def recipient_list(self) -> list[dict[str, Any]]:
        return [{"id": r.id, "name": r.name, "kind": r.kind, "where": r.where,
                 "display": f"{r.name} ({r.id}, {r.where})"} for r in seed.RECIPIENTS]

    # ── dispensing ──────────────────────────────────────────────────────────
    def _row(self, user: seed.User, dispense_id: str) -> dict[str, Any]:
        with self.store.db() as db:
            row = db.execute("SELECT * FROM dispenses WHERE id = ? AND username = ?",
                             (dispense_id, user.username)).fetchone()
        if row is None:
            raise ApiError(404, f"No dispense {dispense_id}.")
        return dict(row)

    def _open_dispenses(self, username: str) -> list[dict[str, Any]]:
        with self.store.db() as db:
            rows = db.execute("SELECT * FROM dispenses WHERE username = ? AND status IN (?, ?)",
                              (username, *OPEN_STATES)).fetchall()
        return [dict(r) for r in rows]

    def _update(self, dispense_id: str, **fields: Any) -> None:
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.store.db() as db:
            db.execute(f"UPDATE dispenses SET {sets} WHERE id = ?", (*fields.values(), dispense_id))

    def dispense_view(self, row: dict[str, Any]) -> dict[str, Any]:
        m = self.medicines[row["medicine_id"]]
        r = self.recipients[row["recipient_id"]]
        done = [s for s in row["steps"].split(",") if s]
        remaining = [s for s in STEPS if s not in done]
        allowed: list[str] = []
        if row["status"] == "open":
            allowed = remaining if self.has("step_order_unenforced") else remaining[:1]
        recipient = {"id": r.id, "name": r.name, "kind": r.kind, "where": r.where}
        view = {
            "id": row["id"], "status": row["status"], "created": row["created"], "completed": row["completed"],
            "username": row["username"], "witness": row["witness"],
            "medicine": {"id": m.id, "display": m.display, "schedule": m.schedule, "controlled": bool(m.schedule)},
            "location": self.location_view(row["bin"]), "quantity": row["quantity"], "recipient": recipient,
            "needs_witness": bool(m.schedule), "count_required": bool(m.schedule),
            "steps_done": done, "next_step": remaining[0] if remaining else None, "allowed_steps": allowed,
            "ready_to_confirm": row["status"] == "open" and not remaining,
            "count_entered": row["count_entered"], "discrepancy": bool(row["discrepancy"]),
        }
        view["summary"] = f"{row['quantity']} x {m.display} to {r.name} ({r.id})"
        return view

    def start(self, user: seed.User, medicine_id: str, bin_id: str, recipient_id: str, quantity: int) -> dict[str, Any]:
        with self._lock:
            open_now = self._open_dispenses(user.username)
            if open_now:
                raise ApiError(409, f"Finish or cancel dispense {open_now[0]['id']} first.")
            m = self.medicines.get(medicine_id)
            if m is None:
                raise ApiError(404, f"No medicine {medicine_id}.")
            if bin_id not in {b for b, _ in m.stock}:
                raise ApiError(422, f"{m.display} is not stocked in bin {bin_id}.")
            if recipient_id not in self.recipients:
                raise ApiError(422, "Choose a patient or a nurse.")
            if not 1 <= quantity <= MAX_QUANTITY:
                raise ApiError(422, f"Quantity must be 1 to {MAX_QUANTITY}.")
            if m.schedule == "CII" and user.role != "Pharmacist":
                raise ApiError(403, "Schedule II medicines must be dispensed by a pharmacist.")
            on_hand = self.store.on_hand(bin_id)
            if on_hand == 0:
                raise ApiError(409, f"{m.display} is out of stock in bin {bin_id}.")
            if quantity > on_hand:
                raise ApiError(409, f"Only {on_hand} left in bin {bin_id}.")
            number = self.store.meta("next_dispense")
            self.store.set_meta("next_dispense", number + 1)
            dispense_id = f"D-{number:04d}"
            status = "awaiting_witness" if m.schedule else "open"
            with self.store.db() as db:
                db.execute("INSERT INTO dispenses (id, created, username, medicine_id, bin, quantity, recipient_id, "
                           "witness, status, steps, discrepancy) VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, '', 0)",
                           (dispense_id, self.store.now(), user.username, m.id, bin_id, quantity, recipient_id, status))
            self.store.log(user.username, "dispense_started",
                           f"{dispense_id}: {quantity} x {m.display} from {bin_id} to {recipient_id}")
            return self.dispense_view(self._row(user, dispense_id))

    def witness(self, user: seed.User, dispense_id: str, ticket: str | None, username: str | None,
                password: str | None) -> dict[str, Any]:
        with self._lock:
            row = self._row(user, dispense_id)
            if row["status"] != "awaiting_witness":
                raise ApiError(409, "This dispense needs no witness.")
            if ticket:
                witness, method = self._use_ticket(ticket)
            else:
                found = self._check_password((username or "").strip().lower(), password or "")
                if found is None:
                    self.store.log(user.username, "witness_refused", f"{dispense_id}: wrong password")
                    raise ApiError(401, "Witness user name or password is wrong.")
                witness, method = found, "password"
            problem = ""
            if not witness.active:
                problem = "This account is disabled. See your supervisor."
            elif witness.role != "Pharmacist":
                problem = "A witness must be a pharmacist."
            elif witness.username == user.username and not self.has("witness_same_user"):
                problem = "The witness must be a different pharmacist."
            if problem:
                self.store.log(user.username, "witness_refused", f"{dispense_id}: {witness.username}: {problem}")
                raise ApiError(403, problem)
            self._update(dispense_id, witness=witness.username, status="open")
            self.store.log(user.username, "witness_verified", f"{dispense_id}: {witness.username} by {method}")
            return self.dispense_view(self._row(user, dispense_id))

    def step(self, user: seed.User, dispense_id: str, step: str) -> dict[str, Any]:
        with self._lock:
            row = self._row(user, dispense_id)
            if step not in STEPS:
                raise ApiError(404, f"No step {step}.")
            if row["status"] == "awaiting_witness":
                raise ApiError(409, "A witness must verify this dispense first.")
            if row["status"] != "open":
                raise ApiError(409, f"Dispense {dispense_id} is {row['status']}.")
            view = self.dispense_view(row)
            if step in view["steps_done"]:
                raise ApiError(409, f"The {step} is already open.")
            if step not in view["allowed_steps"]:
                raise ApiError(409, f"Open the {view['next_step']} first.")
            shown = self._shown_bin(row["bin"])
            try:
                if step == "cabinet":
                    self.twin.unlock(shown.cabinet)
                elif step == "section":
                    self.twin.section(shown.cabinet, shown.section)
                elif step == "drawer":
                    self.twin.drawer(shown.cabinet, shown.section, shown.drawer)
                else:
                    self.twin.open_bin(shown.id)
            except TwinOffline:
                raise ApiError(503, CABINET_DOWN) from None
            except TwinRefused as exc:
                raise ApiError(409, f"The cabinet refused: {exc.message}") from None
            self._update(dispense_id, steps=",".join([*view["steps_done"], step]))
            self.store.log(user.username, "cabinet_step", f"{dispense_id}: {step} ({shown.id})")
            return self.dispense_view(self._row(user, dispense_id))

    def confirm(self, user: seed.User, dispense_id: str, count: int | None) -> dict[str, Any]:
        with self._lock:
            row = self._row(user, dispense_id)
            view = self.dispense_view(row)
            if not view["ready_to_confirm"]:
                raise ApiError(409, "Open the cabinet, section, drawer and bin first.")
            if view["count_required"]:
                if count is None:
                    raise ApiError(422, "Count what is left in the bin.")
                if count < 0:
                    raise ApiError(422, "The count cannot be negative.")
            shown = self._shown_bin(row["bin"])
            try:
                self.twin.take(shown.id, row["quantity"])
            except TwinOffline:
                raise ApiError(503, CABINET_DOWN) from None
            except TwinRefused as exc:
                raise ApiError(409, f"The cabinet refused: {exc.message}") from None
            self._close_cabinet()
            expected = self.store.on_hand(row["bin"]) - row["quantity"]
            discrepancy = view["count_required"] and count != expected
            if not self.has("stock_not_decremented"):
                with self.store.db() as db:
                    db.execute("UPDATE stock SET on_hand = on_hand - ? WHERE bin = ?", (row["quantity"], row["bin"]))
            self._update(dispense_id, status="completed", completed=self.store.now(), count_entered=count,
                         expected_count=expected, discrepancy=int(discrepancy))
            self.store.log(user.username, "dispense_completed", f"{dispense_id}: {view['summary']}")
            if discrepancy:
                self.store.log(user.username, "count_discrepancy",
                               f"{dispense_id}: bin {row['bin']} counted {count}, record {expected}")
            return self.dispense_view(self._row(user, dispense_id))

    def cancel(self, user: seed.User, dispense_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._row(user, dispense_id)
            if row["status"] not in OPEN_STATES:
                raise ApiError(409, f"Dispense {dispense_id} is {row['status']}.")
            if row["steps"]:
                self._close_cabinet()
            self._update(dispense_id, status="cancelled", completed=self.store.now())
            self.store.log(user.username, "dispense_cancelled", dispense_id)
            return self.dispense_view(self._row(user, dispense_id))

    def _close_cabinet(self) -> None:
        try:
            self.twin.close()
        except (TwinOffline, TwinRefused):
            self.store.log("system", "twin_close_failed", "the cabinet did not confirm it closed")

    def history(self) -> list[dict[str, Any]]:
        with self.store.db() as db:
            rows = db.execute("SELECT * FROM dispenses ORDER BY id DESC").fetchall()
        return [self.dispense_view(dict(r)) for r in rows]
