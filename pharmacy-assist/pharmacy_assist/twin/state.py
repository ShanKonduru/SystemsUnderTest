"""The physical world, simulated: two cabinets of bins, and the three readers at the station.

The cabinets keep their own counts. They are what is really in the bins, which a test compares the server's
record against. They also enforce the physical order of access: a section only lights in an unlocked cabinet, a
drawer only opens in the lit section, a bin only opens in the open drawer, and only an open bin can be taken from.
``close()`` closes everything and locks the cabinets.

The readers do not identify anyone. Like real hardware they only report what they read (a fingerprint template id,
a badge UID, a barcode) as numbered events, which the server reads with ``events(since)``.

A scanned package lights the bins that hold it (the "guiding light"), so you can see where it is before a dispense
starts. Locating is not access: the cabinet stays locked. The light goes out on the next scan or when a cabinet is
unlocked or closed.

State is written to ``twin.json`` after every change, so a restart keeps what is in the bins.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pharmacy_assist import seed

DEVICES = ("fingerprint", "rfid", "barcode")
MAX_EVENTS = 500


class TwinError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Twin:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.RLock()
        if path is not None and path.is_file():
            self._load(json.loads(path.read_text(encoding="utf-8")))
        else:
            self.reset()

    # ── lifecycle ───────────────────────────────────────────────────────────
    def reset(self) -> None:
        with self._lock:
            labels = {b: m for m in seed.MEDICINES for b, _ in m.stock}
            counts = {b: n for m in seed.MEDICINES for b, n in m.stock}
            self.bins: dict[str, dict[str, Any]] = {
                b.id: {"label": labels[b.id].display if b.id in labels else "", "count": counts.get(b.id, 0)}
                for b in seed.all_bins()
            }
            self.unlocked: str | None = None
            self.lit_section: tuple[str, int] | None = None
            self.open_drawer: tuple[str, int, int] | None = None
            self.open_bin: str | None = None
            self.located: list[str] = []
            self.events: list[dict[str, Any]] = []
            self.log: list[dict[str, Any]] = []
            self.seq = 0
            self._record("reset", "cabinets restocked from the seed, all closed and locked")

    def _load(self, data: dict[str, Any]) -> None:
        self.bins = data["bins"]
        self.unlocked = data["unlocked"]
        self.lit_section = tuple(data["lit_section"]) if data["lit_section"] else None  # type: ignore[assignment]
        self.open_drawer = tuple(data["open_drawer"]) if data["open_drawer"] else None  # type: ignore[assignment]
        self.open_bin = data["open_bin"]
        self.located = data.get("located", [])          # absent in a twin.json saved before locating existed
        self.events, self.log, self.seq = data["events"], data["log"], data["seq"]

    def _save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"bins": self.bins, "unlocked": self.unlocked, "lit_section": self.lit_section,
                "open_drawer": self.open_drawer, "open_bin": self.open_bin, "located": self.located, "events": self.events,
                "log": self.log, "seq": self.seq}
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(temp, self.path)

    def _record(self, kind: str, detail: str) -> None:
        self.log.append({"at": _now(), "kind": kind, "detail": detail})
        del self.log[:-MAX_EVENTS]
        self._save()

    # ── the readers ─────────────────────────────────────────────────────────
    def read(self, device: str, value: str) -> dict[str, Any]:
        value = (value or "").strip()
        if device not in DEVICES:
            raise TwinError(404, f"no such device: {device}")
        if not value or len(value) > 64:
            raise TwinError(422, f"the {device} reader needs a value of 1 to 64 characters")
        with self._lock:
            self.seq += 1
            event = {"seq": self.seq, "at": _now(), "device": device, "value": value}
            self.events.append(event)
            del self.events[:-MAX_EVENTS]
            if device == "barcode":
                self._locate(value)
            self._record(device, value)
            return event

    def _locate(self, code: str) -> None:
        medicine = next((m for m in seed.MEDICINES if m.barcode == code), None)
        self.located = [b for b, _ in medicine.stock] if medicine else []
        if medicine:
            self.log.append({"at": _now(), "kind": "locate", "detail": f"{medicine.display}: {', '.join(self.located)}"})

    def events_since(self, since: int) -> dict[str, Any]:
        with self._lock:
            return {"events": [e for e in self.events if e["seq"] > since], "last": self.seq}

    # ── the cabinets ────────────────────────────────────────────────────────
    def unlock(self, cabinet: str) -> None:
        with self._lock:
            if cabinet not in seed.CABINETS:
                raise TwinError(404, f"no such cabinet: {cabinet}")
            if self.unlocked and self.unlocked != cabinet:
                raise TwinError(409, f"Cabinet {self.unlocked} is open: close it first")
            self.unlocked, self.located = cabinet, []
            self._record("unlock", f"cabinet {cabinet} unlocked")

    def light_section(self, cabinet: str, section: int) -> None:
        with self._lock:
            self._check(cabinet, section, 1, 1)
            if self.unlocked != cabinet:
                raise TwinError(409, f"Cabinet {cabinet} is locked")
            self.lit_section, self.open_drawer, self.open_bin = (cabinet, section), None, None
            self._record("section", f"cabinet {cabinet} section {section} lit")

    def open_drawer_at(self, cabinet: str, section: int, drawer: int) -> None:
        with self._lock:
            self._check(cabinet, section, drawer, 1)
            if self.lit_section != (cabinet, section):
                raise TwinError(409, f"Section {section} of cabinet {cabinet} is not lit")
            self.open_drawer, self.open_bin = (cabinet, section, drawer), None
            self._record("drawer", f"cabinet {cabinet} section {section} drawer {drawer} opened")

    def open_bin_at(self, bin_id: str) -> None:
        with self._lock:
            b = self._bin(bin_id)
            if self.open_drawer != (b.cabinet, b.section, b.drawer):
                raise TwinError(409, f"Drawer {b.drawer} of section {b.section} is not open")
            self.open_bin = b.id
            self._record("bin", f"bin {b.id} lid opened")

    def take(self, bin_id: str, quantity: int) -> int:
        with self._lock:
            b = self._bin(bin_id)
            if quantity < 1:
                raise TwinError(422, "quantity must be at least 1")
            if self.open_bin != b.id:
                raise TwinError(409, f"Bin {b.id} is not open")
            count = self.bins[b.id]["count"]
            if count < quantity:
                raise TwinError(409, f"Bin {b.id} holds {count}: cannot take {quantity}")
            self.bins[b.id]["count"] = count - quantity
            self._record("take", f"{quantity} taken from bin {b.id}, {count - quantity} left")
            return count - quantity

    def close(self) -> None:
        with self._lock:
            self.unlocked, self.lit_section, self.open_drawer, self.open_bin = None, None, None, None
            self.located = []
            self._record("close", "all closed and locked")

    def _check(self, cabinet: str, section: int, drawer: int, number: int) -> None:
        self._bin(f"{cabinet}-{section}-{drawer}-{number:02d}")

    def _bin(self, bin_id: str) -> seed.Bin:
        try:
            return seed.Bin.parse(bin_id)
        except ValueError as exc:
            raise TwinError(404, str(exc)) from None

    # ── what the simulator page and tests see ──────────────────────────────
    def state(self) -> dict[str, Any]:
        with self._lock:
            cabinets = []
            for cabinet, title in seed.CABINETS.items():
                sections = []
                for s in range(1, seed.SECTIONS + 1):
                    drawers = []
                    for d in range(1, seed.DRAWERS + 1):
                        bins = []
                        for n in range(1, seed.BINS + 1):
                            bin_id = f"{cabinet}-{s}-{d}-{n:02d}"
                            bins.append({"id": bin_id, "number": n, **self.bins[bin_id],
                                         "open": self.open_bin == bin_id, "located": bin_id in self.located})
                        drawers.append({"number": d, "open": self.open_drawer == (cabinet, s, d),
                                        "located": any(b["located"] for b in bins), "bins": bins})
                    sections.append({"number": s, "lit": self.lit_section == (cabinet, s),
                                     "located": any(d["located"] for d in drawers), "drawers": drawers})
                cabinets.append({"id": cabinet, "title": title,
                                 "door": "unlocked" if self.unlocked == cabinet else "locked",
                                 "located": any(s["located"] for s in sections), "sections": sections})
            return {"cabinets": cabinets, "open_bin": self.open_bin, "located": list(self.located),
                    "last_event": self.seq,
                    "log": list(reversed(self.log[-40:]))}

    def counts(self) -> dict[str, int]:
        with self._lock:
            return {b: v["count"] for b, v in self.bins.items() if v["label"] or v["count"]}
