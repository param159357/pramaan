"""Chainage, unit and vocabulary normalisation.

Rule: a normaliser returns None when it cannot read a value. It never guesses.
"""
from __future__ import annotations

import math
import re
from typing import Any

# Build plan §5.5. The metres part must be < 1000 to be a chainage.
CH_RE = re.compile(r"(?i)\b(?:ch\.?|km)?\s*(\d{1,3})\s*[+/]\s*(\d{1,3}(?:\.\d+)?)\b")
KM_DEC_RE = re.compile(r"(?i)^\s*(?:km\.?)\s*(\d{1,3})\.(\d{3})\s*$")
BARE_M_RE = re.compile(r"^\s*(\d{5,6})(?:\.\d+)?\s*$")

ERROR_VALUES = {"#N/A", "#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!"}


def is_error(v: Any) -> bool:
    return isinstance(v, str) and v.strip() in ERROR_VALUES


def parse_chainage(v: Any) -> int | None:
    """Return chainage in whole metres, or None.

    Accepts 12+500 · 12+500.00 · Ch.12/500 · km 12.500 · bare 5–6 digit metres
    (as text or as a number). Anything else → None.
    """
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None
        if 10_000 <= v < 1_000_000:
            return int(round(v))
        return None
    s = str(v).strip()
    if not s or is_error(s):
        return None
    m = KM_DEC_RE.match(s)
    if m:
        return int(m.group(1)) * 1000 + int(m.group(2))
    m = BARE_M_RE.match(s)
    if m:
        return int(round(float(s)))
    m = CH_RE.search(s)
    if m:
        metres = float(m.group(2))
        if metres >= 1000:
            return None
        return int(round(int(m.group(1)) * 1000 + metres))
    return None


def format_chainage(m: int | None) -> str:
    if m is None:
        return "—"
    return f"{m // 1000}+{m % 1000:03d}"


def norm_text(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v)).strip()


def slug(v: Any) -> str:
    s = norm_text(v).lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "_"


TCS_RE = re.compile(r"(?i)^\s*tcs\s*[-_ ]?\s*(\d{1,2})\s*([a-z]?)\s*$")


def norm_tcs(v: Any) -> str | None:
    """'TCS-1', 'tcs 13a', 'TCS13A' → 'TCS-1', 'TCS-13A'. 'Retained' stays 'Retained'."""
    if v is None:
        return None
    s = norm_text(v)
    m = TCS_RE.match(s)
    if m:
        return f"TCS-{int(m.group(1))}{m.group(2).upper()}"
    if s.lower() == "retained":
        return "Retained"
    return None


def norm_number(v: Any) -> str | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        r = round(v, 6)
        return str(int(r)) if r == int(r) else repr(r)
    return None


def norm_value(v: Any) -> str | None:
    if v is None:
        return None
    n = norm_number(v)
    if n is not None:
        return n
    s = norm_text(v)
    if not s:
        return None
    t = norm_tcs(s)
    return t if t else s


# ---- structure vocabulary -------------------------------------------------

# Ordered: the first pattern that matches wins, so specific before general.
STRUCTURE_VOCAB: list[tuple[re.Pattern, str]] = [
    (re.compile(r"(?i)\bl\.?v\.?u\.?p\b|light vehicular"), "LVUP"),
    (re.compile(r"(?i)\bs\.?v\.?u\.?p\b|small vehicular"), "SVUP"),
    (re.compile(r"(?i)\bv\.?u\.?p\b|vehicular under\s*pass"), "VUP"),
    (re.compile(r"(?i)\bp\.?u\.?p\b|pedestrian under\s*pass"), "PUP"),
    (re.compile(r"(?i)\bc\.?u\.?p\b|cattle under\s*pass"), "CUP"),
    (re.compile(r"(?i)\br\.?o\.?b\b|road over bridge"), "ROB"),
    (re.compile(r"(?i)\bflyover\b|\bfly over\b"), "FLYOVER"),
    (re.compile(r"(?i)viaduct|elevated corridor"), "VIADUCT"),
    (re.compile(r"(?i)\bf\.?o\.?b\b|foot over bridge"), "FOB"),
    (re.compile(r"(?i)major\s*bridge|\bmjb\b"), "MAJOR_BRIDGE"),
    (re.compile(r"(?i)minor\s*bridge|\bmnb\b"), "MINOR_BRIDGE"),
    (re.compile(r"(?i)pipe\s*culvert|\bhpc\b"), "PIPE_CULVERT"),
    (re.compile(r"(?i)box\s*culvert"), "BOX_CULVERT"),
    (re.compile(r"(?i)slab\s*culvert"), "SLAB_CULVERT"),
    (re.compile(r"(?i)canal\s*syphon|syphon"), "CANAL_SYPHON"),
]

FAMILY = {
    "MAJOR_BRIDGE": "BRIDGE", "MINOR_BRIDGE": "BRIDGE",
    "PIPE_CULVERT": "CULVERT", "BOX_CULVERT": "CULVERT", "SLAB_CULVERT": "CULVERT",
    "CANAL_SYPHON": "CULVERT",
    "VUP": "GRADE_SEPARATOR", "LVUP": "GRADE_SEPARATOR", "SVUP": "GRADE_SEPARATOR",
    "PUP": "GRADE_SEPARATOR", "CUP": "GRADE_SEPARATOR", "FLYOVER": "GRADE_SEPARATOR",
    "ROB": "GRADE_SEPARATOR", "VIADUCT": "GRADE_SEPARATOR", "FOB": "FOB",
    "TCS_SEGMENT": "SEGMENT",
    "EARTHWORK_STATION": "STATION",
    "PROFILE_STATION": "STATION",
}


def norm_structure_type(v: Any) -> str | None:
    if v is None:
        return None
    s = norm_text(v)
    for pat, code in STRUCTURE_VOCAB:
        if pat.search(s):
            return code
    return None


def family_of(entity_type: str) -> str:
    return FAMILY.get(entity_type, entity_type)
