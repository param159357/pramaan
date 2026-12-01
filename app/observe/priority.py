"""Priority — the first axis. How much it matters if the observation is true.

Priority never reads confidence. A SAFETY_CRITICAL observation is CRITICAL even at
confidence 0.3; low confidence changes how it is presented (verify first), never its band.
"""
from __future__ import annotations

CRITICAL, MAJOR, MINOR, INFO = "CRITICAL", "MAJOR", "MINOR", "INFO"
PRIORITIES = (CRITICAL, MAJOR, MINOR, INFO)

SAFETY_CRITICAL = "SAFETY_CRITICAL"   # geometry, clearance, superelevation, structural
CONTRACTUAL = "CONTRACTUAL"           # what the contract schedules bind the concessionaire to
QUANTITY = "QUANTITY"                 # drives measured quantities
FINANCIAL = "FINANCIAL"               # drives cost
DOCUMENTATION = "DOCUMENTATION"       # traceability and document control
IMPACTS = (SAFETY_CRITICAL, CONTRACTUAL, QUANTITY, FINANCIAL, DOCUMENTATION)

RUPEES_ESCALATE = 1e7        # ≥ Rs 1 Cr of potential financial exposure escalates one band
SHARE_ESCALATE = 0.25        # ≥ 25% of the project length affected escalates one band


def _up(p: str) -> str:
    i = PRIORITIES.index(p)
    return PRIORITIES[max(0, i - 1)]


def priority(impact: str, base: str, magnitude: dict | None = None) -> str:
    """Band from impact class, the check's base band, and magnitude. No confidence input."""
    if impact not in IMPACTS:
        raise ValueError(f"unknown impact class {impact!r}")
    if base not in PRIORITIES:
        raise ValueError(f"unknown priority {base!r}")
    if impact == SAFETY_CRITICAL:
        return CRITICAL
    m = magnitude or {}
    p = base
    if impact == FINANCIAL and abs(m.get("rupees", 0)) >= RUPEES_ESCALATE:
        p = _up(p)
    if impact in (CONTRACTUAL, QUANTITY) and m.get("share", 0) >= SHARE_ESCALATE:
        p = _up(p)
    return p
