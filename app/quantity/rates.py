"""Rates — from the RA sheet of the cost estimate, and from nowhere else.

Non-negotiable 4: no external rate ever enters a calculation. An item whose reference is not in
RA is left unpriced and says so; it is never priced from the abstract's own rate column, which
is only checked against RA.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.model.normalise import norm_value
from app.validate.data import doc_labels

RA_SHEET = "RA"


@dataclass
class Rate:
    item_no: str
    name: str | None
    rate: float
    unit: str | None
    evidence: dict          # the RA rate cell


def norm_ref(v) -> str | None:
    """'3.6', 3.6 and ' 3.6 ' are one reference; '5.2.ii' stays itself."""
    n = norm_value(v)
    return None if n is None else n.strip().lower()


def ra_rates(con, case_id: str) -> dict[str, Rate]:
    labels = doc_labels(con, case_id)
    recs: dict[str, dict[str, dict]] = {}
    # by entity type, not sheet name: the RA sheet is recognised by its headers if it is renamed (load.SPECS)
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type='RATE_ITEM'"
                         " ORDER BY row_no", (case_id,)):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        recs.setdefault(a["record_id"], {})[a["attribute"]] = a
    out: dict[str, Rate] = {}
    for attrs in recs.values():
        ref = norm_ref((attrs.get("item_no") or {}).get("value_norm"))
        ra = attrs.get("rate")
        try:
            rate = float(ra["value_norm"]) if ra else None
        except (TypeError, ValueError):
            rate = None
        if ref and rate is not None and ref not in out:
            out[ref] = Rate(ref, (attrs.get("item") or {}).get("value_raw"), rate,
                            (attrs.get("unit") or {}).get("value_raw"), ra)
    return out
