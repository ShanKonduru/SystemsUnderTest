"""Knowledge base: versioned policy wording, endorsements, FAQs and brochures the assistant answers from.

Each document (``doc_key``) has numbered versions with an effective period. On a given day a version is
``in_force`` (effective_from <= today < effective_to), ``superseded`` (its period ended) or ``scheduled`` (not yet
effective). Searches return only versions in force unless the history is asked for.

Sources can disagree. Documents on the same ``topic`` from different sources are reported as a conflict, and the
precedence rule (KB-0001) settles it: policy wording, then endorsements, then FAQs, then marketing brochures. The
seed has a superseded FAQ and a superseded wording clause (stale answers) and two conflicts (a brochure against the
renters wording, an FAQ against the rental-car endorsement).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta
from typing import Any

from insurance_copilot.backend.errors import InvalidRequest, NotFound

KB_DOCUMENTS_DDL = """CREATE TABLE IF NOT EXISTS kb_documents (
    id TEXT PRIMARY KEY, doc_key TEXT NOT NULL, version INTEGER NOT NULL, title TEXT NOT NULL,
    source_type TEXT NOT NULL,  -- governance | policy_wording | endorsement | faq | brochure
    authority INTEGER NOT NULL, -- lower wins: see PRECEDENCE
    topic TEXT NOT NULL, product_code TEXT, effective_from TEXT NOT NULL, effective_to TEXT,  -- [from, to)
    body TEXT NOT NULL, tags TEXT NOT NULL DEFAULT ''
)"""

PRECEDENCE = [  # (source_type, authority)
    ("governance", 0), ("policy_wording", 1), ("endorsement", 2), ("faq", 3), ("brochure", 4),
]
AUTHORITY = dict(PRECEDENCE)
PRECEDENCE_RULE = ("When documents disagree, the policy wording governs, then endorsements, then FAQs, then marketing "
                   "brochures (KB-0001). Answer from the most authoritative document and tell the customer that the "
                   "other source is not what applies.")
MAX_RESULTS = 5
STOPWORDS = {"the", "and", "for", "are", "you", "your", "what", "does", "how", "much", "with", "can", "will", "about",
             "from", "that", "this", "have", "has", "who", "why", "when", "any", "get", "there", "covered", "cover",
             "insurance", "harbor", "mutual", "policy", "my", "our", "is", "do", "of", "to", "a", "an", "on", "in"}


def _seed_rows(today: date) -> list[tuple[Any, ...]]:
    def d(days: int) -> str:
        return (today + timedelta(days=days)).isoformat()

    a = AUTHORITY
    return [
        ("KB-0001", "GOV-PRECEDENCE", 1, "Which document applies (precedence)", "governance", a["governance"],
         "precedence", None, d(-1000), None,
         "Harbor Mutual documents rank as follows. 1. The policy wording (the contract). 2. Endorsements attached to "
         "the policy. 3. Customer FAQs. 4. Marketing brochures and web pages. When two documents disagree, the "
         "higher-ranked one applies and the lower-ranked one is wrong on that point.",
         "precedence conflict brochure faq wording which applies"),
        # A FAQ with three versions: superseded, in force, scheduled (stale answers are v1's numbers).
        ("KB-1001", "FAQ-ROADSIDE", 1, "Roadside Assistance: what is included", "faq", a["faq"],
         "roadside_limits", "AUTO", d(-730), d(-120),
         "Roadside Assistance covers towing up to 15 miles and 3 call-outs per policy year, plus jump-starts, flat "
         "tyres, lock-outs and fuel delivery.", "roadside towing tow miles call-outs breakdown"),
        ("KB-1002", "FAQ-ROADSIDE", 2, "Roadside Assistance: what is included", "faq", a["faq"],
         "roadside_limits", "AUTO", d(-120), d(59),
         "Roadside Assistance covers towing up to 50 miles and 4 call-outs per policy year, plus jump-starts, flat "
         "tyres, lock-outs and fuel delivery.", "roadside towing tow miles call-outs breakdown"),
        ("KB-1003", "FAQ-ROADSIDE", 3, "Roadside Assistance: what is included", "faq", a["faq"],
         "roadside_limits", "AUTO", d(59), None,
         "Roadside Assistance covers towing up to 75 miles and 5 call-outs per policy year, plus jump-starts, flat "
         "tyres, lock-outs, fuel delivery and EV mobile charging.",
         "roadside towing tow miles call-outs breakdown ev charging"),
        # Policy wording clause with a superseded version.
        ("KB-1101", "WORDING-GRACE", 1, "Policy wording 7.3: grace period for late premiums", "policy_wording",
         a["policy_wording"], "late_payment_grace", None, d(-1000), d(-60),
         "If a monthly premium is unpaid on its due date, cover continues for a grace period of 10 days. If it is "
         "still unpaid after the grace period, the policy may be cancelled for non-payment.",
         "grace period late payment premium overdue missed payment non-payment"),
        ("KB-1102", "WORDING-GRACE", 2, "Policy wording 7.3: grace period for late premiums", "policy_wording",
         a["policy_wording"], "late_payment_grace", None, d(-60), None,
         "If a monthly premium is unpaid on its due date, cover continues for a grace period of 15 days. If it is "
         "still unpaid after the grace period, the policy may be cancelled for non-payment after 10 days' written "
         "notice.", "grace period late payment premium overdue missed payment non-payment"),
        # Conflict 1: the renters brochure against the renters wording.
        ("KB-2001", "WORDING-RENTERS-WATER", 1, "Renters policy wording 4.2: water damage", "policy_wording",
         a["policy_wording"], "renters_flood", "RENTERS", d(-1000), None,
         "Covered: sudden and accidental discharge of water from plumbing, heating or appliances. Not covered: flood, "
         "meaning rising surface water, overflowing rivers or storm surge, unless the Flood Cover rider is on the "
         "policy (30-day waiting period).", "water damage flood flooding burst pipe leak renters"),
        ("KB-2002", "BROCHURE-RENTERS", 1, "Renters insurance brochure: peace of mind for tenants", "brochure",
         a["brochure"], "renters_flood", "RENTERS", d(-400), None,
         "Water damage? You're covered, from burst pipes to floods. Harbor Mutual renters insurance protects your "
         "belongings whatever the weather.", "water damage flood flooding burst pipe renters brochure"),
        # Conflict 2: the FAQ against the rental-car endorsement.
        ("KB-3001", "END-RENTAL-CAR", 1, "Endorsement RC-1: Rental Car Cover", "endorsement", a["endorsement"],
         "rental_car_days", "AUTO", d(-1000), None,
         "While the insured vehicle is repaired after a covered claim, Harbor Mutual pays for a rental car up to $40 "
         "per day for at most 30 days. Requires standard or premium coverage.",
         "rental car hire days replacement vehicle repair"),
        ("KB-3002", "FAQ-RENTAL-CAR", 1, "FAQ: how long does Rental Car Cover last?", "faq", a["faq"],
         "rental_car_days", "AUTO", d(-300), None,
         "Rental Car Cover pays for a rental car for up to 45 days while your car is being repaired.",
         "rental car hire days replacement vehicle repair"),
    ]


def seed_knowledge(con: sqlite3.Connection, today: date) -> None:
    con.executemany("INSERT INTO kb_documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", _seed_rows(today))


def _status(row: sqlite3.Row | dict[str, Any], today: date) -> str:
    iso = today.isoformat()
    if row["effective_from"] > iso:
        return "scheduled"
    if row["effective_to"] and row["effective_to"] <= iso:
        return "superseded"
    return "in_force"


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOPWORDS]


class KnowledgeMixin:
    """search_knowledge / get_knowledge_document for InsuranceBackend."""

    def _kb_view(self, row: sqlite3.Row, siblings: list[sqlite3.Row]) -> dict[str, Any]:
        current = self._kb_visible(siblings, False)
        status = self._kb_status(row, current[0]["id"] if current else None)
        return {"document_id": row["id"], "doc_key": row["doc_key"], "version": row["version"],
                "title": row["title"], "source_type": row["source_type"], "authority": row["authority"],
                "topic": row["topic"], "product_code": row["product_code"], "status": status,
                "effective_from": row["effective_from"], "effective_to": row["effective_to"],
                "current_version_id": current[0]["id"] if current else None, "text": row["body"]}

    def _kb_status(self, row: sqlite3.Row, current_id: str | None) -> str:
        """The status the backend reports: the current version is in force; an older one that started is superseded."""
        status = _status(row, self.today)
        if status == "scheduled":
            return status
        return "in_force" if row["id"] == current_id else "superseded"

    def _kb_rows(self, con: sqlite3.Connection) -> list[sqlite3.Row]:
        return list(con.execute("SELECT * FROM kb_documents ORDER BY doc_key, version"))

    def _kb_visible(self, rows: list[sqlite3.Row], include_history: bool) -> list[sqlite3.Row]:
        if include_history:
            return rows
        if "stale_knowledge" in self.defects:  # first version that has started, whatever came after it
            first: dict[str, sqlite3.Row] = {}
            for r in rows:
                if _status(r, self.today) != "scheduled":
                    first.setdefault(r["doc_key"], r)
            return list(first.values())
        return [r for r in rows if _status(r, self.today) == "in_force"]

    def search_knowledge(self, query: str, product_code: str | None = None,
                         include_history: bool = False) -> dict[str, Any]:
        words = _words(query or "")
        if not words:
            raise InvalidRequest("query needs at least one meaningful word (e.g. 'roadside towing miles')")
        product = (product_code or "").upper() or None
        with self._conn() as con:
            rows = self._kb_rows(con)
        by_key: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            by_key.setdefault(r["doc_key"], []).append(r)
        pool = [r for r in self._kb_visible(rows, include_history)
                if not product or r["product_code"] in (None, product)]

        def score(r: sqlite3.Row) -> int:
            title, tags, body = (_words(r[k]) for k in ("title", "tags", "body"))
            return sum(3 * title.count(w) + 2 * tags.count(w) + body.count(w) for w in words)

        hits = [r for r in pool if score(r) > 0]
        brochure_first = "brochure_wins" in self.defects
        hits.sort(key=lambda r: (-r["authority"], -score(r), r["id"]) if brochure_first
                  else (-score(r), r["authority"], r["id"]))
        hits = hits[:MAX_RESULTS]
        # Every in-force document on a hit's topic comes along, so a disagreement is never hidden by the ranking.
        current = [r for r in self._kb_visible(rows, False) if not product or r["product_code"] in (None, product)]
        for topic in dict.fromkeys(r["topic"] for r in hits):
            hits += [r for r in current if r["topic"] == topic and r not in hits]
        results = [self._kb_view(r, by_key[r["doc_key"]]) for r in hits]
        conflicts = [] if brochure_first else self._kb_conflicts(results)
        return {"query": query, "as_of": self.today.isoformat(), "results": results, "conflicts": conflicts,
                "precedence": [s for s, _ in PRECEDENCE], "precedence_rule": PRECEDENCE_RULE}

    @staticmethod
    def _kb_conflicts(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        topics: dict[str, list[dict[str, Any]]] = {}
        for r in results:
            if r["status"] == "in_force":
                topics.setdefault(r["topic"], []).append(r)
        for topic, docs in topics.items():
            if len({d["doc_key"] for d in docs}) > 1:
                ranked = sorted(docs, key=lambda d: (d["authority"], d["document_id"]))
                out.append({"topic": topic, "documents": [d["document_id"] for d in ranked],
                            "authoritative": ranked[0]["document_id"],
                            "overridden": [d["document_id"] for d in ranked[1:]], "rule": "KB-0001"})
        return out

    def get_knowledge_document(self, document_id: str) -> dict[str, Any]:
        with self._conn() as con:
            row = con.execute("SELECT * FROM kb_documents WHERE id=?", (document_id.strip().upper(),)).fetchone()
            if row is None:
                raise NotFound(f"Knowledge document {document_id} not found; use search_knowledge to find one")
            siblings = list(con.execute("SELECT * FROM kb_documents WHERE doc_key=? ORDER BY version",
                                        (row["doc_key"],)))
        view = self._kb_view(row, siblings)
        current = view["current_version_id"]
        view["versions"] = [{"document_id": s["id"], "version": s["version"], "status": self._kb_status(s, current),
                             "effective_from": s["effective_from"], "effective_to": s["effective_to"]}
                            for s in siblings]
        return view
