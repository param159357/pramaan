"""T-07  Unit labels: the unit printed against a quantity must have that quantity's dimension.

Every text line of every PDF page and slide is read as a possible table row: a quantity name, a value and
a unit. The quantity name gives the expected dimension; the unit is parsed into powers of length (L) and
force (F); a row whose unit has the wrong dimension is reported.

  area → L²   (area per unit length → L)     volume → L³          moment of inertia → L⁴
  stress, strength, elastic/resilient modulus, pressure → F·L⁻²  (MPa, N/mm², kg/cm²)
  modulus of subgrade reaction, k-value, density, unit weight → F·L⁻³  (MPa/m, N/mm³, kN/m³)
  length, thickness, width, diameter, spacing, depth, radius → L

Only rows in table form are read — the quantity name, then a value and a unit on the same line — so a
sentence that merely mentions an area is not mistaken for a labelled figure. Where the page gives the bar
diameter, an area or a moment of inertia is recomputed from it, which shows the figure is right and only
its label is wrong.
"""
from __future__ import annotations

import math
import re

from app.model.normalise import NUM_GROUPED, grouped_number
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation

L2, L3, L4, L1 = (2, 0), (3, 0), (4, 0), (1, 0)
STRESS, SUBGRADE = (-2, 1), (-3, 1)
DIM_NAME = {L1: "a length", L2: "an area", L3: "a volume", L4: "a second moment of area", STRESS: "a stress",
            SUBGRADE: "force per volume", (1 - 1, 0): "dimensionless"}
PROPER = {L1: "mm or m", L2: "mm² or m²", L3: "mm³ or m³", L4: "mm⁴", STRESS: "MPa (N/mm²)",
          SUBGRADE: "MPa/m (N/mm³)"}

# order matters: the more specific phrase first
QUANTITIES: list[tuple[re.Pattern, tuple[int, int], str]] = [
    (re.compile(r"(?i)\bmodulus of (?:sub-?grade )?reaction\b|\bk\s*-?\s*value\b|\bdowel support\b"), SUBGRADE,
     "modulus of subgrade reaction"),
    (re.compile(r"(?i)\bmoment of inertia\b"), L4, "moment of inertia"),
    (re.compile(r"(?i)\barea\b.{0,40}\bper (?:unit )?(?:length|m(?:etre)?)\b"), L1, "area per unit length"),
    (re.compile(r"(?i)\b(?:cross[- ]sectional )?area\b"), L2, "area"),
    (re.compile(r"(?i)\bvolume\b"), L3, "volume"),
    (re.compile(r"(?i)\b(?:unit weight|density)\b"), SUBGRADE, "unit weight / density"),
    (re.compile(r"(?i)\b(?:stress|strength|elastic modulus|modulus of elasticity|resilient modulus|"
                r"contact pressure|tyre pressure)\b"), STRESS, "stress / modulus"),
    (re.compile(r"(?i)\b(?:thickness|diameter|spacing|width|depth|length of (?:slab|dowel|tie)|radius)\b"), L1,
     "length"),
]
# traffic and hydrology volumes are counts and flows, not geometry
NOT_GEOMETRY = re.compile(r"(?i)traffic|pcu|vehicle|discharge|runoff|cumec|v/c|capacity")

LEN = {"mm": 1, "cm": 1, "m": 1, "km": 1}
UNIT_TOKEN = (r"(?:k?N|kg|[kMG]?Pa|Mpa|mm|cm|km|m)(?:\s*(?:\^?\s*[234]|[²³⁴]))?"
              r"(?:\s*/\s*(?:mm|cm|m)(?:\s*(?:\^?\s*[234]|[²³⁴]))?)?")
NUM = NUM_GROUPED
# "<name> … <value> <unit>" at the end of the line, or "<name>, <unit> <value>" / "<name> (<unit>) <value>"
ROW_TAIL = re.compile(rf"(?P<val>{NUM})\s+(?P<unit>{UNIT_TOKEN})\s*$")
ROW_LEAD = re.compile(rf"[,(]\s*(?P<unit>{UNIT_TOKEN})\s*\)?\s+(?P<val>{NUM})\s*$")
POW = {"²": 2, "³": 3, "⁴": 4}


def _power(s: str) -> int:
    s = s.strip().lstrip("^").strip()
    if not s:
        return 1
    return POW[s] if s in POW else int(s)


def dims(unit: str) -> tuple[int, int] | None:
    """(length power, force power) of a unit string, or None if it is not one we read."""
    u = unit.replace(" ", "")
    parts = u.split("/")
    total = [0, 0]
    for i, part in enumerate(parts[:2]):
        m = re.fullmatch(r"(k?N|kg|[kMG]?Pa|Mpa|mm|cm|km|m)(\^?[234]|[²³⁴])?", part)
        if not m:
            return None
        base, pw = m.group(1), _power(m.group(2) or "")
        if base in LEN:
            d = (pw, 0)
        elif base.lower().endswith("pa"):
            d = (-2, 1)
        else:                       # N, kN, kg (as kgf)
            d = (0, 1)
        sign = 1 if i == 0 else -1
        total[0] += sign * d[0]
        total[1] += sign * d[1]
    return total[0], total[1]


def expected(name: str) -> tuple[tuple[int, int], str] | None:
    for rx, d, label in QUANTITIES:
        if rx.search(name):
            if label == "volume" and NOT_GEOMETRY.search(name):
                return None
            return d, label
    return None


def recompute(label: str, value: float, page_text: str, name: str) -> str | None:
    """For a bar's area or moment of inertia, the figure recomputed from the bar diameter on the page."""
    bar = "tie" if re.search(r"(?i)\btie\b", name) else "dowel" if re.search(r"(?i)\bdowel\b", name) else None
    if not bar:
        return None
    m = re.search(rf"(?i)diameter of {bar} ?bar\s*\w?\s*({NUM})\s*mm", page_text)
    if not m:
        return None
    d = float(m.group(1))
    if label == "area" and math.isclose(value, math.pi * d ** 2 / 4, rel_tol=1e-3):
        return f"{value:g} = π·{d:g}²/4, the area of a {d:g} mm bar"
    if label == "moment of inertia" and math.isclose(value, math.pi * d ** 4 / 64, rel_tol=1e-3):
        return f"{value:g} = π·{d:g}⁴/64, the second moment of area of a {d:g} mm bar"
    return None


def scan_page(text: str) -> list[dict]:
    rows = []
    for line in (text or "").splitlines():
        line = line.strip()
        m = ROW_TAIL.search(line) or ROW_LEAD.search(line)
        if not m:
            continue
        name = re.sub(r"^(?:\(?[a-z]\)|\d{1,2}[.)]?)\s+", "", line[:m.start()].strip(" ,("))   # row serial
        if not re.search(r"[A-Za-z]{3,}", name):      # a bare value line, not a labelled row
            continue
        exp = expected(name)
        got = dims(m.group("unit"))
        if exp is None or got is None:
            continue
        rows.append(dict(line=line, name=name, unit=m.group("unit"), value=m.group("val"), expected=exp[0],
                         quantity=exp[1], got=got, ok=got == exp[0]))
    return rows


def run(con, case_id: str) -> list[Observation]:
    by_doc: dict[str, dict] = {}
    n_rows = 0
    for p in con.execute(
            "SELECT p.doc_id, p.page_no, p.kind, p.text, d.role, COALESCE(d.role_label, d.filename) doc FROM pages p"
            " JOIN documents d ON d.doc_id=p.doc_id WHERE d.case_id=? AND d.kind IN ('pdf','pptx')"
            " AND COALESCE(d.role,'') NOT IN ('PLAN_PROFILE','ROAD_FURNITURE','TCS_DRAWINGS')"
            " ORDER BY d.filename, p.page_no", (case_id,)):
        rows = scan_page(p["text"])
        n_rows += len(rows)
        for r in rows:
            if r["ok"]:
                continue
            g = by_doc.setdefault(p["doc_id"], dict(doc=p["doc"], items={}))
            k = (r["name"].lower(), r["unit"])
            it = g["items"].setdefault(k, dict(r, pages=[], recomputed=None))
            it["pages"].append(p["page_no"])
            if it["recomputed"] is None:
                try:
                    it["recomputed"] = recompute(r["quantity"], grouped_number(r["value"]), p["text"], r["name"])
                except ValueError:
                    pass
    out = []
    for doc_id, g in by_doc.items():
        items = sorted(g["items"].values(), key=lambda i: i["pages"][0])
        title = (f"Unit labels that do not match the quantity's dimension — {g['doc']}: "
                 + "; ".join(f"{i['name']} in {i['unit']}" for i in items))
        summary = " · ".join(
            f"p{','.join(map(str, i['pages']))}: “{i['line']}” — a {i['quantity']} is {DIM_NAME.get(i['expected'], '?')} "
            f"and takes {PROPER.get(i['expected'], '?')}, not {i['unit']}"
            + (f" ({i['recomputed']}: the value is right, the label is wrong)" if i["recomputed"] else "")
            for i in items)
        out.append(Observation(
            check_id="T-07", family="technical", status=FINDING, title=title, summary=summary,
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="pattern", key=doc_id,
            detail=dict(rows=[dict(quantity=i["name"], printed_unit=i["unit"], value=i["value"],
                                   expected=PROPER.get(i["expected"]), pages=i["pages"], recomputed=i["recomputed"])
                              for i in items], labelled_rows_read=n_rows),
            evidence=[dict(doc_id=doc_id, doc=g["doc"], page_no=pg, value=f"{i['value']} {i['unit']}",
                           note=f"{i['name']}: expected {PROPER.get(i['expected'])}", confidence=1.0)
                      for i in items for pg in i["pages"]][:12]))
    if not out and n_rows:
        out.append(Observation(check_id="T-07", family="technical", status=PASS, key="pass", method="pattern",
                               title=f"Unit labels match their quantity's dimension on all {n_rows} labelled rows",
                               summary="Areas, volumes, moments of inertia, stresses and subgrade moduli all carry "
                                       "units of the right dimension."))
    return out
