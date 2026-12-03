"""The profile band on the Plan & Profile sheets (build plan §5.4).

The profile table is drawn with chainage running down the page and the bands as vertical
columns. Horizontal (1,0) spans are clustered by x; the chainage column is the one whose
values are mostly chainages, the level columns the ones whose values are mostly levels.
Each level column is read at the chainage's y.

Bands are named from the rotated (0,1) labels in the sheet margin — a label belongs to the
column whose x-extent contains it ('PRO. FRL', 'ERL/EGL', 'EGL AT 15 M FROM CL(LHS)' …).
The FRL is then confirmed independently by smoothness: it is the only band that follows
grades and parabolas, so its second difference is the smallest. A sheet where the label
and the smoothness disagree is reported, not silently trusted.

Service-road profile sheets (bands 'SERVICE ROAD AT LHS/RHS') repeat main-line chainages
with a different road's levels; they are recognised and set aside, never mixed into the
main-line stations.

Adjacent sheets overlap, so a station is often printed twice. Every repeat is compared
with the first reading; the first is kept as the evidence.
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from app.drawings.vector import Bbox, Span, open_doc, spans
from app.model.normalise import CH_BAND, ch_metres

CH_RE = re.compile(r"^" + CH_BAND + r"$")
LV_RE = re.compile(r"^\d{2,3}\.\d{2,3}$")
COL_BIN = 8          # pt; x bin for column clustering (§5.4)
ROW_TOL = 6          # pt; a level belongs to the chainage row within this y distance
MIN_ROWS = 10
BANDS = ("frl_m", "frl_lhs_m", "frl_rhs_m", "egl_cl_m", "egl_15l_m", "egl_15r_m")
BAND_LABEL = {"frl_m": "FRL", "frl_lhs_m": "FRL at LHS", "frl_rhs_m": "FRL at RHS", "egl_cl_m": "EGL at CL",
              "egl_15l_m": "EGL 15 m LHS", "egl_15r_m": "EGL 15 m RHS"}
FRL_BANDS = ("frl_m", "frl_lhs_m", "frl_rhs_m")
SIDE_RE = re.compile(r"^(LHS|RHS)$")


def band_of(label: str) -> str | None:
    u = re.sub(r"\s+", " ", label.upper())
    if "FRL" in u:   # divided sections carry one FRL per carriageway
        return "frl_lhs_m" if u.endswith("LHS") else "frl_rhs_m" if u.endswith("RHS") else "frl_m"
    if "15" in u and "LHS" in u:
        return "egl_15l_m"
    if "15" in u and "RHS" in u:
        return "egl_15r_m"
    if "EGL" in u or "ERL" in u:
        return "egl_cl_m"
    return None


@dataclass
class Reading:
    value: str
    bbox: Bbox
    page_no: int


@dataclass
class Station:
    chainage_m: int
    chainage_raw: str
    page_no: int
    bbox: Bbox                                   # the chainage span
    levels: dict[str, Reading] = field(default_factory=dict)
    pages: list[int] = field(default_factory=list)


@dataclass
class PageResult:
    page_no: int
    stations: list[Station]
    columns: dict[str, str]                      # band → label as printed
    unlabelled: int                              # level columns with no recognisable label
    frl_by_smoothness: bool | None               # None when it could not be judged
    service_road: bool = False                   # a service-road profile sheet, not the main line


@dataclass
class Harvest:
    pages: list[PageResult] = field(default_factory=list)
    stations: list[Station] = field(default_factory=list)          # distinct, by chainage
    occurrences: list[Station] = field(default_factory=list)       # every reading, repeats included
    repeats: int = 0
    repeat_conflicts: list[dict] = field(default_factory=list)
    _by: dict[int, Station] = field(default_factory=dict, repr=False)

    @property
    def readings(self) -> int:
        return sum(len(s.levels) for s in self.stations)

    @property
    def main_pages(self) -> list[PageResult]:
        return [p for p in self.pages if not p.service_road]

    @property
    def service_road_pages(self) -> list[int]:
        return [p.page_no for p in self.pages if p.service_road]

    @property
    def smoothness_disagreements(self) -> list[int]:
        return [p.page_no for p in self.pages if p.frl_by_smoothness is False]


def _to_m(ch: str) -> int:
    m = CH_RE.match(ch)
    return ch_metres(m.group(1), m.group(2))


def _roughness(vals: list[float]) -> float:
    """Median |third difference|: zero on grades and on parabolas, which is all an FRL is."""
    d3 = [abs(vals[i + 2] - 3 * vals[i + 1] + 3 * vals[i] - vals[i - 1]) for i in range(1, len(vals) - 2)]
    return statistics.median(d3) if d3 else float("inf")


def profile_page(page_spans: list[Span], page_no: int) -> PageResult | None:
    hv = [s for s in page_spans if s.dir == (1.0, 0.0) and (CH_RE.match(s.text) or LV_RE.match(s.text))]
    cols: dict[int, list[Span]] = defaultdict(list)
    for s in hv:
        cols[round(s.bbox[0] / COL_BIN) * COL_BIN].append(s)
    chcol = next((k for k, v in sorted(cols.items())
                  if len(v) >= MIN_ROWS and sum(1 for s in v if CH_RE.match(s.text)) > 0.8 * len(v)), None)
    if chcol is None:
        return None
    lvcols = sorted(k for k, v in cols.items() if k != chcol and len(v) >= MIN_ROWS
                    and sum(1 for s in v if LV_RE.match(s.text)) > 0.8 * len(v))
    if not lvcols:
        return None
    top = min(s.bbox[1] for s in cols[chcol])
    labels = [s for s in page_spans if s.dir == (0.0, 1.0) and s.bbox[3] <= top]
    if any("SERVICE ROAD" in s.text.upper() for s in labels):
        return PageResult(page_no, [], {}, len(lvcols), None, service_road=True)
    texts: dict[int, str] = {}
    for k in lvcols:
        x0 = min(s.bbox[0] for s in cols[k])
        x1 = max(s.bbox[2] for s in cols[k])
        # a rotated label reads in descending x; multi-line labels join in that order
        texts[k] = " ".join(s.text for s in sorted(labels, key=lambda s: -s.cx) if x0 <= s.cx <= x1)
    # 'PRO. FRL AT' printed once over two columns, then 'RHS' / 'LHS' under each: the bare
    # side inherits its stem from the column that carries the other side
    for k, t in texts.items():
        m = SIDE_RE.match(t)
        if m:
            other = "RHS" if m.group(1) == "LHS" else "LHS"
            stem = next((u[: -len(other)] for u in texts.values() if u.endswith(" " + other)), None)
            if stem:
                texts[k] = stem + m.group(1)
    names: dict[int, str] = {}
    printed: dict[str, str] = {}
    for k in lvcols:
        text = texts[k]
        b = band_of(text) if text else None
        if b and b not in printed:
            names[k] = b
            printed[b] = text
    stations = []
    for c in sorted(cols[chcol], key=lambda s: s.bbox[1]):
        if not CH_RE.match(c.text):
            continue
        st = Station(_to_m(c.text), c.text.replace(" ", "+"), page_no, c.bbox, pages=[page_no])
        for k, band in names.items():
            near = [(abs(s.bbox[1] - c.bbox[1]), s) for s in cols[k]
                    if abs(s.bbox[1] - c.bbox[1]) < ROW_TOL and LV_RE.match(s.text)]
            if near:
                s = min(near, key=lambda t: t[0])[1]
                st.levels[band] = Reading(s.text, s.bbox, page_no)
        stations.append(st)
    # FRL by smoothness, judged on stations that carry every labelled band
    smooth = None
    full = [s for s in stations if all(b in s.levels for b in names.values())]
    frl = [b for b in names.values() if b in FRL_BANDS]
    if frl and len(names) > len(frl) and len(full) >= 5:
        rough = {b: _roughness([float(s.levels[b].value) for s in full]) for b in names.values()}
        # ties allowed: a band that repeats the FRL is as smooth as the FRL
        smooth = max(rough[b] for b in frl) <= min(rough[b] for b in names.values() if b not in FRL_BANDS)
    return PageResult(page_no, stations, printed, len(lvcols) - len(names), smooth)


def add_page(h: Harvest, pr: PageResult | None) -> None:
    """Fold one sheet into the harvest: first reading of a station is kept, repeats compared."""
    if pr is None:
        return
    h.pages.append(pr)
    for st in pr.stations:
        h.occurrences.append(st)
        first = h._by.get(st.chainage_m)
        if first is None:
            h._by[st.chainage_m] = st
            continue
        h.repeats += 1
        first.pages.append(st.page_no)
        for b, r in st.levels.items():
            f = first.levels.get(b)
            if f is None:
                first.levels[b] = r
            elif f.value != r.value:
                h.repeat_conflicts.append(dict(chainage=first.chainage_raw, band=b, page=first.page_no,
                                               value=f.value, other_page=st.page_no, other_value=r.value))
    h.stations = [h._by[k] for k in sorted(h._by)]


def harvest(path: Path | str) -> Harvest:
    h = Harvest()
    with open_doc(path) as doc:
        for page in doc:
            add_page(h, profile_page(list(spans(page)), page.number + 1))
    return h
