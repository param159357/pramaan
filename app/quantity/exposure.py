"""Pricing a quantity variance at the DPR's own rates.

Wording rule (non-negotiable 3): a priced variance is *potential financial exposure pending
reconciliation* — a request to reconcile, never a finding of excess.
"""
from __future__ import annotations

UNIT_ALIASES = {"sqmt": "sqm", "sq.m": "sqm", "sq.m.": "sqm", "sqm": "sqm", "m2": "sqm",
                "cum": "cum", "cu.m": "cum", "cu.m.": "cum", "m3": "cum",
                "hectare": "ha", "ha": "ha", "metre": "m", "m": "m", "rm": "m"}
# (from, to) → factor; identical units are 1.0
CONVERT = {("sqm", "ha"): 1e-4, ("ha", "sqm"): 1e4}


def norm_unit(u) -> str | None:
    if u is None:
        return None
    return UNIT_ALIASES.get(str(u).strip().lower().rstrip("."), str(u).strip().lower())


def factor(frm, to) -> float | None:
    a, b = norm_unit(frm), norm_unit(to)
    if a is None or b is None:
        return None
    if a == b:
        return 1.0
    return CONVERT.get((a, b))


def crore(rupees: float) -> str:
    return f"Rs {rupees / 1e7:,.2f} Cr"


def lakh(rupees: float) -> str:
    return f"Rs {rupees / 1e5:,.2f} lakh"


def rupees(v: float) -> str:
    """Crore at or above Rs 1 Cr, lakh below."""
    return crore(v) if abs(v) >= 1e7 else lakh(v)


def indian(n: float, decimals: int = 2) -> str:
    """12,52,034.50 — Indian digit grouping, as the cost estimate prints it."""
    neg = n < 0
    s = f"{abs(n):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return ("-" if neg else "") + whole + (f".{frac}" if frac else "")
