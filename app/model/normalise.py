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


# A number as consultants type it into a text cell: 'Rs. 156.21', '13,14,636.22', '3800 m', '1900,00'.
# Strict on purpose — the whole cell must be one number with at most a currency prefix and a unit suffix — so
# '2 x 12.775', 'SP:84-2019' or '116+670' are never read as numbers.
_NUM_BODY = (r"(?P<ind>\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d+)?)"      # Indian grouping 13,14,636.22
             r"|(?P<wes>\d{1,3}(?:,\d{3})+(?:\.\d+)?)"             # Western grouping 1,314,636.22
             r"|(?P<dc>\d+,\d{1,2})"                              # decimal comma 1900,00
             r"|(?P<plain>\d+(?:\.\d+)?)")
_UNIT = r"(?:m|mm|cm|km|cum|cu\.?\s?m|sqm|sq\.?\s?m|m2|m3|m²|m³|mm2|mm3|mm²|mm³|%|nos?\.?|kg|mt|t|ha|rmt?)"
DECORATED_NUM_RE = re.compile(r"(?i)^\s*(?P<cur>rs\.?|inr|₹)?\s*(?P<neg>-)?\s*(?:" + _NUM_BODY + r")\s*(?P<unit>"
                              + _UNIT + r")?\s*$")


def parse_number(v: Any, decorated_only: bool = False) -> float | None:
    """A float from a number or from a number typed as text (see DECORATED_NUM_RE); None otherwise.

    decorated_only: a plain '123.45' string returns None — only text with a currency prefix, a unit, digit
    grouping or a decimal comma is converted (what norm_value needs, so plain numeric text keeps its form).
    """
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if isinstance(v, float) and (math.isnan(v) or math.isinf(v)) else float(v)
    if not isinstance(v, str):
        return None
    m = DECORATED_NUM_RE.match(v)
    if not m:
        return None
    if decorated_only and m.group("plain") and not (m.group("cur") or m.group("unit")):
        return None
    if m.group("dc"):
        body = m.group("dc").replace(",", ".")
    else:
        body = (m.group("ind") or m.group("wes") or m.group("plain")).replace(",", "")
    x = float(body)
    return -x if m.group("neg") else x


def norm_value(v: Any) -> str | None:
    if v is None:
        return None
    n = norm_number(v)
    if n is not None:
        return n
    s = norm_text(v)
    if not s:
        return None
    x = parse_number(s, decorated_only=True)
    if x is not None:
        return norm_number(x)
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


# ---- patterns every reader and check shares ------------------------------------------------------------
# The only place chainage, number and date patterns are written. Checks build their row patterns from these
# fragments instead of keeping their own: a private copy is how R-09 came to read '136+320' and nothing else
# (the A2 format mutation X10), while parse_chainage beside it read every form.
#
# Chainage fragments capture exactly two groups (km, metres), so a row pattern built from them keeps its
# group numbers. Which fragment to use depends on how much the context already proves:
#   CH_TEXT   free running text: '136+320' only — a dotted '136.320' is indistinguishable from a decimal
#   CH_ROW    a chainage column / a labelled chainage (row start, 'Ch.', '(CH. …)'): also 'Ch.136/320',
#             '136/320', '136.320', 'Km 136.320' — every form parse_chainage accepts
#   CH_DEC    a station with decimal metres, '138+398.74' (drawing HIPs, Schedule D)
#   CH_LABELLED  'km 136.320' / 'Ch. 136+320' where the label is required (from–to ranges in prose)
#   CH_BAND   the profile band of a drawing, '136 320' or '136+320', a whole token
CH_TEXT = r"(\d{3})\s*\+\s*(\d{3})"
CH_ROW = r"(?:(?:Ch|CH|ch|Km|KM|km)\.?\s*)?(\d{3})\s*[+/.]\s*(\d{3})"
CH_DEC = r"(\d{1,3})\s*\+\s*(\d{1,3}(?:\.\d+)?)"
CH_DEC3 = r"(\d{3})\s*\+\s*(\d{3}(?:\.\d+)?)"
CH_LABELLED = r"(?:km|ch)\.?\s*(\d{1,3})\s*[.+/]\s*(\d{3})"
CH_BAND = r"(\d{3})[+ ](\d{3})"
CH_TOKEN = r"\d{1,3}\+\d{3}(?:\.\d+)?"          # one chainage token, no groups (table cells, interval lines)


def nc(fragment: str) -> str:
    """The same fragment with its groups made non-capturing (for findall / for a row pattern's tail)."""
    return re.sub(r"\((?!\?)", "(?:", fragment)


def ch_metres(km: str, m: str) -> int:
    """Whole metres from the two groups of a chainage fragment."""
    return int(km) * 1000 + int(float(m))


def ch_decimal(km: str, m: str) -> float:
    return int(km) * 1000 + float(m)


# Numbers in running text and in cells
NUM = r"[-+]?\d+(?:\.\d+)?"                     # a plain decimal (search after commas are removed)
NUM_GROUPED = r"\d[\d,]*(?:\.\d+)?"             # with digit grouping, as printed: '2,35,65,25,539.00'
NUM_GROUPED_RE = re.compile(r"^[-+]?" + NUM_GROUPED + r"$")
_FIRST_NUM_RE = re.compile(NUM)
CURRENCY_RE = re.compile(r"^(?:Rs\.?|INR|₹)\s*", re.I)


def first_number(v: Any) -> float | None:
    """The first number in a string, digit grouping ignored ('R = 1,000.000 m' → 1000.0)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = _FIRST_NUM_RE.search(str(v if v is not None else "").replace(",", ""))
    return float(m.group(0)) if m else None


def first_number_text(v: Any) -> str | None:
    """As first_number, but the number as printed (decimals kept: '55.000')."""
    m = _FIRST_NUM_RE.search(str(v if v is not None else "").replace(",", ""))
    return m.group(0) if m else None


def leading_number_text(v: Any) -> str | None:
    """A number at the very start of a string, grouping ignored ('100 KM/H' → '100')."""
    m = re.match(NUM, str(v if v is not None else "").strip().replace(",", ""))
    return m.group(0) if m else None


# Dates as the DPRs print them
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
MONTH_ALT = "|".join(MONTHS)
DATE_DMY = r"(\d{1,2})-(\d{1,2})-(\d{4})"                       # 12-04-2025 (three groups)
DATE_ORDINAL = r"(\d{1,2})(?:st|nd|rd|th)?\s+(" + MONTH_ALT + r")\s+(\d{4})"   # 12th April 2025 (three groups)
DATE_NUMERIC = r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})"     # 12/04/2025 · 12.04.2025 · 12-04-2025, day first (three groups)


def date_text(day: str, month: str, year: str) -> str | None:
    """'12 April 2025' from the three groups of DATE_ORDINAL or DATE_NUMERIC; None if the month is not one."""
    if month.isdigit():
        mo = int(month)
        if not 1 <= mo <= 12 or not 1 <= int(day) <= 31:
            return None
        return f"{int(day)} {MONTHS[mo - 1]} {year}"
    return f"{int(day)} {month.title()} {year}"


def grouped_number(s: str) -> float:
    """A number printed with digit grouping, as a regex built on NUM_GROUPED matched it: '2,35,65,539' → 235655539."""
    return float(str(s).replace(",", ""))
