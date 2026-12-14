"""HIP alignment blocks on the drawing sheets (build plan §5.3).

Each horizontal intersection point is annotated on the Plan & Profile and Road Furniture
sheets as a block of short spans:

    HIP CH. 117+445.17 KM
    R = 8696.348 m     Lc = 300.000 m     Ls1 = NR     Ls2 = NR
    N = 2381777.5961   E = 378409.8084    Δ = 1° 58' 36"
    Design Speed (V) = 100 km/h           e(%) = NC

The block is assembled spatially, not from the page's reading order: every field span is
given to the nearest header on the sheet. Headers clipped at a sheet edge ('HIP CH. 164+')
still take their fields — and are then discarded — so a clipped block never lends its
fields to a neighbour. The same HIP is usually drawn on two overlapping sheets; the
harvest keeps every occurrence and `distinct()` folds them, reporting any that disagree.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.drawings.vector import Bbox, Span, open_doc, spans, union
from app.model.normalise import CH_DEC, NUM, leading_number_text

HEADER_RE = re.compile(r"^HIP\s*CH\.\s*" + CH_DEC + r"\s*KM$", re.I)
PARTIAL_RE = re.compile(r"^HIP\b", re.I)
KEYS = r"(?i:Design\s*Speed\s*\(V\))|(?i:e\s*\(%\))|Ls1|Ls2|Lc|R|N|E|Δ"   # labels in any case: 'DESIGN SPEED (V)'
FIELD_RE = re.compile(rf"(?<![A-Za-z])({KEYS})\s*=\s*(.*?)\s*(?=(?<![A-Za-z])(?:{KEYS})\s*=|$)")
ATTR = {"R": "radius_m", "LC": "lc_m", "LS1": "ls1_m", "LS2": "ls2_m", "N": "northing", "E": "easting",
        "Δ": "deflection", "V": "design_speed_kmph", "E%": "superelevation_pct"}
MAX_DIST = 45.0        # pt; a field further than this from every header belongs to no block
NUM_RE = re.compile(r"^" + NUM)
DMS_RE = re.compile(r"^(\d+)\s*°\s*(\d+)\s*['′]\s*(\d+(?:\.\d+)?)\s*[\"″]?")
COMPARED = ("radius_m", "lc_m", "ls1_m", "ls2_m", "design_speed_kmph", "superelevation_pct",
            "deflection", "northing", "easting")


@dataclass
class HipField:
    attribute: str
    raw: str
    norm: str | None
    bbox: Bbox


@dataclass
class HipBlock:
    station_raw: str          # '117+445.17'
    station_m: float          # 117445.17
    page_no: int
    bbox: Bbox                # header + fields
    header_bbox: Bbox
    fields: dict[str, HipField] = field(default_factory=dict)
    pages: list[int] = field(default_factory=list)       # every sheet it is drawn on (after distinct())
    conflicts: list[dict] = field(default_factory=list)  # repeats that disagree (after distinct())

    def value(self, attr: str) -> str | None:
        f = self.fields.get(attr)
        return None if f is None else f.norm

    @property
    def complete(self) -> bool:
        return "radius_m" in self.fields and "design_speed_kmph" in self.fields


def _key(k: str) -> str:
    k = re.sub(r"\s+", "", k).upper()
    if k.startswith("DESIGNSPEED"):
        return "V"
    if k.startswith("E(%"):
        return "E%"
    return k


def norm_field(attr: str, raw: str) -> str | None:
    """Numbers as plain decimal strings; NR / NC kept as codes; Δ in decimal degrees."""
    s = raw.strip()
    if re.fullmatch(r"(?i)N\.?R\.?|N\.?C\.?", s):
        return s.replace(".", "").upper()
    if attr == "deflection":
        m = DMS_RE.match(s)
        if not m:
            return None
        return f"{int(m.group(1)) + int(m.group(2)) / 60 + float(m.group(3)) / 3600:.6f}"
    t = leading_number_text(s)
    if t is None:
        return None
    return f"{float(t):g}" if attr in ("design_speed_kmph", "superelevation_pct") else t


def _decimals(s: str) -> int:
    return len(s.split(".", 1)[1]) if "." in s else 0


def same_value(a: str | None, b: str | None) -> bool:
    """Equal as printed, allowing for precision: 55.000 = 55.00, 370195.8002 = 370195.8
    (the more precise figure, rounded to the other's decimals, gives the other)."""
    if a is None or b is None:
        return a is b
    try:
        x, y = float(a), float(b)
    except ValueError:
        return a.strip().upper() == b.strip().upper()
    d = min(_decimals(a), _decimals(b))
    return round(x, d) == round(y, d)


def _rect_dist(a: Bbox, b: Bbox) -> float:
    dx = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
    return (dx * dx + dy * dy) ** 0.5


LABEL_ONLY_RE = re.compile(rf"^\s*(?:{KEYS})\s*=\s*$")
GAP_SIZES = 10.0       # a value up to 10 × the font size past its label, on the same line, belongs to it


def join_split_fields(page_spans: list[Span]) -> list[Span]:
    """'e(%) =' and '9.0' set as two spans on one line, with a gap between: one field 'e(%) = 9.0'.

    The value is the nearest span after the label along the text direction, on the same line (across-offset under
    half the font size), within GAP_SIZES font sizes, that is a bare value: no '=' of its own, not a header.
    """
    used: set[int] = set()
    out: list[Span] = []
    for i, s in enumerate(page_spans):
        if i in used:
            continue
        if LABEL_ONLY_RE.match(s.text):
            ax = 0 if abs(s.dir[0]) >= abs(s.dir[1]) else 1          # along-axis: x for (1,0), y for (0,±1)
            sign = 1 if s.dir[ax] >= 0 else -1
            end = s.bbox[2 + ax] if sign > 0 else s.bbox[ax]
            best = None
            for j, v in enumerate(page_spans):
                if j == i or j in used or v.dir != s.dir or "=" in v.text or not v.text.strip() \
                        or HEADER_RE.match(v.text) or PARTIAL_RE.match(v.text):
                    continue
                across = abs((v.bbox[1 - ax] + v.bbox[3 - ax]) / 2 - (s.bbox[1 - ax] + s.bbox[3 - ax]) / 2)
                start = v.bbox[ax] if sign > 0 else v.bbox[2 + ax]
                gap = (start - end) * sign
                if across < 0.5 * s.size and -0.5 <= gap <= GAP_SIZES * s.size and (best is None or gap < best[0]):
                    best = (gap, j, v)
            if best:
                _, j, v = best
                used.add(j)
                out.append(Span(f"{s.text.strip()} {v.text.strip()}", union([s.bbox, v.bbox]), s.dir, s.size))
                continue
        out.append(s)
    return out


def page_blocks(page_spans: list[Span], page_no: int) -> list[HipBlock]:
    page_spans = join_split_fields(page_spans)
    heads: list[tuple[Span, re.Match | None]] = []
    fields: list[tuple[Span, list[tuple[str, str]]]] = []
    for s in page_spans:
        m = HEADER_RE.match(s.text)
        if m:
            heads.append((s, m))
        elif PARTIAL_RE.match(s.text):
            heads.append((s, None))   # clipped header: a sink, never a block
        else:
            got = [(m.group(1), m.group(2)) for m in FIELD_RE.finditer(s.text)]
            if got and all(m.group(2) for m in FIELD_RE.finditer(s.text)):
                fields.append((s, got))
    if not any(m for _, m in heads):
        return []
    owned: dict[int, list[tuple[Span, list[tuple[str, str]], float]]] = {i: [] for i in range(len(heads))}
    for s, got in fields:
        d, i = min((_rect_dist(s.bbox, h.bbox), i) for i, (h, _) in enumerate(heads))
        if d <= MAX_DIST:
            owned[i].append((s, got, d))
    out = []
    for i, (h, m) in enumerate(heads):
        if m is None:
            continue
        km, metres = m.group(1), m.group(2)
        blk = HipBlock(f"{int(km)}+{metres}", int(km) * 1000 + float(metres), page_no, h.bbox, h.bbox)
        boxes = [h.bbox]
        for s, got, d in sorted(owned[i], key=lambda t: t[2]):   # nearest first: it wins a duplicate key
            for k, raw in got:
                attr = ATTR.get(_key(k))
                if attr and attr not in blk.fields:
                    blk.fields[attr] = HipField(attr, raw, norm_field(attr, raw), s.bbox)
                    boxes.append(s.bbox)
        blk.bbox = union(boxes)
        out.append(blk)
    return out


def harvest(path: Path | str) -> list[HipBlock]:
    """Every complete HIP block on every sheet, in page order (repeats included)."""
    out: list[HipBlock] = []
    with open_doc(path) as doc:
        for page in doc:
            out.extend(b for b in page_blocks(list(spans(page)), page.number + 1) if b.complete)
    return out


def distinct(blocks: list[HipBlock]) -> list[HipBlock]:
    """One block per PI station. The first occurrence is kept as the evidence; repeats on
    other sheets are compared with it field by field and any disagreement is recorded."""
    by: dict[str, HipBlock] = {}
    for b in blocks:
        first = by.get(b.station_raw)
        if first is None:
            b.pages = [b.page_no]
            by[b.station_raw] = b
            continue
        first.pages.append(b.page_no)
        for a in COMPARED:
            x, y = first.value(a), b.value(a)
            if x is not None and y is not None and not same_value(x, y):
                first.conflicts.append(dict(attribute=a, page=first.page_no, value=x,
                                            other_page=b.page_no, other_value=y))
            elif x is None and y is not None:
                first.fields[a] = b.fields[a]
    return sorted(by.values(), key=lambda b: b.station_m)
