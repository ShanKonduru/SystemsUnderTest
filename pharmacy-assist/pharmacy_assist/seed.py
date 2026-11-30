"""The pharmacy, described once: who may sign in, the medicines, where each is stocked, and the recipients.

The server seeds its system of record from this and the twin seeds the physical cabinets from it, so on a fresh
start the record and the cabinets agree. Seed data is a contract (see the README): tests rely on these names,
barcodes, bins and counts.

A bin id like ``A-1-2-03`` is cabinet A, section 1, drawer 2, bin 3.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CABINETS: dict[str, str] = {"A": "Cabinet A - General", "B": "Cabinet B - Controlled"}
SECTIONS, DRAWERS, BINS = 3, 4, 6
BIN_ID = re.compile(r"^([A-Z])-(\d)-(\d)-(\d\d)$")


@dataclass(frozen=True)
class Bin:
    cabinet: str
    section: int
    drawer: int
    bin: int

    @classmethod
    def parse(cls, text: str) -> Bin:
        match = BIN_ID.match(text or "")
        if not match:
            raise ValueError(f"not a bin id: {text!r} (expected like A-1-2-03)")
        cabinet, section, drawer, number = match.group(1), *(int(g) for g in match.groups()[1:])
        if cabinet not in CABINETS or not 1 <= section <= SECTIONS or not 1 <= drawer <= DRAWERS or not 1 <= number <= BINS:
            raise ValueError(f"no such bin: {text!r}")
        return cls(cabinet, section, drawer, number)

    @property
    def id(self) -> str:
        return f"{self.cabinet}-{self.section}-{self.drawer}-{self.bin:02d}"

    @property
    def label(self) -> str:
        return f"Cabinet {self.cabinet} · Section {self.section} · Drawer {self.drawer} · Bin {self.bin:02d}"


def all_bins() -> list[Bin]:
    return [Bin(c, s, d, b) for c in CABINETS for s in range(1, SECTIONS + 1)
            for d in range(1, DRAWERS + 1) for b in range(1, BINS + 1)]


@dataclass(frozen=True)
class User:
    username: str
    full_name: str
    role: str            # Pharmacist or Technician
    fingerprint: str     # the template id the fingerprint reader reports
    badge: str           # the UID the RFID reader reports
    active: bool = True


@dataclass(frozen=True)
class Medicine:
    id: str
    name: str
    strength: str
    form: str
    barcode: str
    schedule: str = ""                      # "", "CII" or "CIV": controlled substances
    stock: tuple[tuple[str, int], ...] = field(default=())

    @property
    def display(self) -> str:
        return f"{self.name} {self.strength} {self.form}"


@dataclass(frozen=True)
class Recipient:
    id: str
    name: str
    kind: str    # Patient or Nurse
    where: str   # a room or a ward


USERS: tuple[User, ...] = (
    User("apatel", "Asha Patel", "Pharmacist", "FP-1001", "04A1B2C3"),
    User("mchen", "Marcus Chen", "Pharmacist", "FP-1002", "04D4E5F6"),
    User("lgarcia", "Lena Garcia", "Technician", "FP-1003", "04778899"),
    User("tbrooks", "Tom Brooks", "Pharmacist", "FP-1004", "04CAFE01", active=False),
)

MEDICINES: tuple[Medicine, ...] = (
    Medicine("M01", "Amoxicillin", "500 mg", "capsule", "0312345000011", "", (("A-1-1-01", 40),)),
    Medicine("M02", "Ibuprofen", "400 mg", "tablet", "0312345000028", "", (("A-1-2-03", 120), ("A-3-3-05", 60))),
    Medicine("M03", "Lisinopril", "10 mg", "tablet", "0312345000035", "", (("A-1-3-02", 60),)),
    Medicine("M04", "Metformin", "500 mg", "tablet", "3612345000042", "", (("A-2-1-05", 80),)),
    Medicine("M05", "Atorvastatin", "20 mg", "tablet", "3612345000059", "", (("A-2-2-01", 45),)),
    Medicine("M06", "Omeprazole", "20 mg", "capsule", "3612345000066", "", (("A-2-4-06", 30),)),
    Medicine("M07", "Acetaminophen", "500 mg", "tablet", "3612345000073", "", (("A-3-1-02", 200),)),
    Medicine("M08", "Ondansetron", "4 mg", "orally disintegrating tablet", "3612345000080", "", (("A-3-2-04", 3),)),
    Medicine("M09", "Insulin glargine", "100 units/mL", "pen", "3612345000097", "", (("A-3-4-01", 0),)),
    Medicine("M10", "Oxycodone", "5 mg", "tablet", "0312345000103", "CII", (("B-1-1-01", 25),)),
    Medicine("M11", "Morphine", "2 mg/mL", "injection", "3612345000110", "CII", (("B-1-2-02", 10),)),
    Medicine("M12", "Lorazepam", "1 mg", "tablet", "3612345000127", "CIV", (("B-2-1-03", 20),)),
)

RECIPIENTS: tuple[Recipient, ...] = (
    Recipient("P-10021", "Ruth Alvarez", "Patient", "Room 304"),
    Recipient("P-10022", "Daniel Kim", "Patient", "Room 312"),
    Recipient("P-10023", "Grace Okafor", "Patient", "Room 318"),
    Recipient("N-201", "Sam Rivera", "Nurse", "Ward 3 East"),
    Recipient("N-202", "Priya Nair", "Nurse", "ICU"),
)

# What the twin's simulator offers besides the enrolled people: a finger, a badge and a package nobody knows.
UNKNOWN_FINGERPRINT = "FP-9999"
UNKNOWN_BADGE = "04000000"
UNKNOWN_BARCODE = "0099999999999"
