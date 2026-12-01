"""Attribute specs: how two statements of one attribute are compared.

Coverage grows by adding a line here, not by writing a check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.ingest.pdf import to_number
from app.model.normalise import norm_tcs, norm_text


@dataclass(frozen=True)
class AttrSpec:
    kind: str                 # 'code' | 'number' | 'text' | 'chainage'
    abs_tol: float = 0.0
    rel_tol: float = 0.0
    label: str = ""


SPECS: dict[str, AttrSpec] = {
    "tcs_code": AttrSpec("code", label="TCS number"),
    "length_m": AttrSpec("number", abs_tol=0.5, label="length (m)"),
    "length_km": AttrSpec("number", abs_tol=0.0005, label="length (km)"),
    "description": AttrSpec("text", label="description"),
    "amount_cr": AttrSpec("number", abs_tol=0.005 + 1e-9, label="amount (Rs Cr)"),
    "amount_rs": AttrSpec("number", rel_tol=1e-9, abs_tol=1.0, label="amount (Rs)"),
    "design_chainage": AttrSpec("chainage", label="design chainage"),
    "existing_chainage": AttrSpec("chainage", label="existing chainage"),
    "terrain": AttrSpec("text", label="terrain"),
}


def _text(v) -> str:
    return re.sub(r"[^a-z0-9≤≥<>.]+", " ", norm_text(v).lower()).strip()


def agree(spec: AttrSpec, a, b) -> bool | None:
    """True / False, or None when either side cannot be read."""
    if a is None or b is None:
        return None
    if spec.kind == "code":
        ca, cb = norm_tcs(a) or norm_text(a), norm_tcs(b) or norm_text(b)
        return ca == cb
    if spec.kind in ("number", "chainage"):
        x, y = to_number(a), to_number(b)
        if x is None or y is None:
            return None
        return abs(x - y) <= max(spec.abs_tol, spec.rel_tol * max(abs(x), abs(y)))
    return _text(a) == _text(b)
