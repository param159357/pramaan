"""The verify-first queue: every finding, in the order a reviewer should open them.

Ordered by priority band, then by confidence ascending inside the band — the two axes are sorted,
never multiplied, so a CRITICAL finding at confidence 0.3 is still first. Each item says why its
confidence is below 1 (which cited values were read uncertainly, and how the check matched them)
and where to look first.
"""
from __future__ import annotations

import json

from app.observe.confidence import HIGH, METHOD

PRIORITY_RANK = {"CRITICAL": 0, "MAJOR": 1, "MINOR": 2, "INFO": 3}
METHOD_TEXT = {"exact": "exact comparison", "tolerance": "compared within a stated tolerance",
               "pattern": "matched on a text pattern", "alignment": "rows aligned across documents by "
               "identifier and description", "fuzzy": "matched on similarity alone"}


def reasons(o) -> list[str]:
    ev = json.loads(o["evidence"] or "[]")
    confs = [e.get("confidence", 1.0) or 1.0 for e in ev]
    base = min(confs) if confs else 1.0
    out = []
    weak = [e for e in ev if (e.get("confidence") or 1.0) < 1.0]
    if weak:
        docs = sorted({e.get("doc") or e.get("doc_id") for e in weak})
        out.append(f"{len(weak)} of {len(ev)} cited values read at confidence {min(confs):.2f} "
                   f"({', '.join(docs)}): a PDF table row not confirmed by the page text")
    factor = o["confidence"] / base if base else 1.0
    if factor < 0.999:
        method = min(METHOD, key=lambda k: abs(METHOD[k] - factor))
        out.append(f"method: {METHOD_TEXT[method]} ({METHOD[method]:.2f})")
    if not ev:
        out.append("aggregate check: no single cell to open")
    return out


def first_look(o) -> dict | None:
    ev = json.loads(o["evidence"] or "[]")
    weak = sorted(ev, key=lambda e: e.get("confidence") or 1.0)
    return weak[0] if weak else None


def verify_queue(con, case_id: str) -> list[dict]:
    rows = con.execute("SELECT * FROM observations WHERE case_id=? AND status='finding'", (case_id,)).fetchall()
    rows = sorted(rows, key=lambda o: (PRIORITY_RANK.get(o["priority"], 9), o["confidence"], o["check_id"], o["title"]))
    return [dict(o=o, verify_first=o["confidence_band"] != HIGH, reasons=reasons(o), look=first_look(o),
                 position=i + 1) for i, o in enumerate(rows)]
