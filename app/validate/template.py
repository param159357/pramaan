"""Residual template text (CHK-24): text carried over from another project or never filled in.

TPL-01  an unfilled placeholder: '[plain/rolling]', '[ ]', 'XXX', '<insert …>'
TPL-02  a chainage range lying far outside this project, in both datums
TPL-03  another Indian state named as if it were this project's
A state name is not residual text when it is
  - in a contract title line: this consultancy covers two projects, and the Pavement Design Report's
    cover names the other one ('Padhi-Dahod section of NH-113 in Gujarat & Rajasthan');
  - in an origin-destination table: OD survey rows name trip destinations ('Odisha Zone-1');
  - in a traffic-growth derivation: that is T-10 (validate/traffic.py), a Major finding of its own.
Signals found on one page or slide are reported together, quoting the text. On a drawing
set the same title-block or sign-face placeholder repeats on every sheet, so a drawing set
gets one observation listing its sheets, not one per sheet.
"""
from __future__ import annotations

import re

from app import config
from app.drawings.load import DRAWING_ROLES
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation

PLACEHOLDER = re.compile(r"\[\s*[A-Za-z][A-Za-z ]*(?:/[A-Za-z ]+)+\s*\]|\[\s*\]|\bX{3,}\b|<\s*insert[^>]*>", re.I)
RANGE = re.compile(r"(?i)\b(?:km|ch)\.?\s*(\d{1,3})\s*[.+]\s*(\d{3})\b\s*(?:to|-|–)\s*(?:km|ch)?\.?\s*(\d{1,3})\s*[.+]\s*(\d{3})\b")
STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Manipur", "Meghalaya",
          "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
          "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"]
STATE_RE = re.compile(r"\b(" + "|".join(map(re.escape, STATES)) + r")\b")
NH_RE = re.compile(r"(?i)\bNH[-\s]?(\d{1,3}[A-Z]?)\b")
PROJECT_STATES = {"Gujarat", "Maharashtra"}
MARGIN_M = 1_000   # a range is residual text when it does not overlap the project at all
# a contract / project title: names a section of a highway the way a title page or contract recital does
TITLE_RE = re.compile(r"(?i)consultancy services|preparation of (?:the )?(?:dpr|detailed project|feasibility)|"
                      r"upgradation of|section of NH[-\s]?\d|has been awarded")
OD_ZONE_RE = re.compile(r"(?i)\bzone[-\s]?\d+\b")
OD_HEAD_RE = re.compile(r"(?i)\borigin\b.*\bdestination\b|\bO-?D\b survey|origin[-\s]destination", re.S)


def _sentence(text: str, start: int, end: int) -> str:
    """The sentence holding text[start:end]: from the previous full stop (or blank line) to the next."""
    a = max(text.rfind(". ", 0, start), text.rfind("\n\n", 0, start))
    b_candidates = [i for i in (text.find(". ", end), text.find("\n\n", end)) if i != -1]
    b = min(b_candidates) + 1 if b_candidates else len(text)
    return re.sub(r"\s+", " ", text[a + 1 if a != -1 else 0:b]).strip()


def is_od_page(text: str) -> bool:
    return len(OD_ZONE_RE.findall(text)) >= 5 or bool(OD_HEAD_RE.search(text))


def state_context(text: str, start: int, end: int) -> str | None:
    """Why a state name here is not residual text, or None if it is."""
    window = re.sub(r"\s+", " ", text[max(0, start - 250):end + 60])
    if TITLE_RE.search(_sentence(text, start, end)) or TITLE_RE.search(window[: 250 + (end - start)]):
        return "contract title"
    if is_od_page(text) and OD_ZONE_RE.search(text[end:end + 40]):
        return "origin-destination table"
    from app.validate.traffic import GROWTH_RE
    if GROWTH_RE.search(_sentence(text, start, end)):
        return "traffic growth derivation (T-10)"
    return None


def _project_span() -> tuple[int, int]:
    lo = min(config.PROJECT_EXTENT_DESIGN[0], *(a["anchor_from"] for a in config.DATUM_SEED if a["kind"] == "anchor"))
    hi = max(config.PROJECT_EXTENT_DESIGN[1], *(a["anchor_from"] for a in config.DATUM_SEED if a["kind"] == "anchor"))
    return lo - MARGIN_M, hi + MARGIN_M


def _quote(text: str, start: int, end: int, pad: int = 90) -> str:
    a, b = max(0, start - pad), min(len(text), end + pad)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:b]).strip() + ("…" if b < len(text) else "")


def scan(text: str) -> list[tuple[str, str, str]]:
    """[(signal, matched, quote)] for one page of text."""
    hits = []
    for m in PLACEHOLDER.finditer(text):
        hits.append(("unfilled placeholder", m.group(0), _quote(text, m.start(), m.end())))
    lo, hi = _project_span()
    for m in RANGE.finditer(text):
        a = int(m.group(1)) * 1000 + int(m.group(2))
        b = int(m.group(3)) * 1000 + int(m.group(4))
        if (a < lo and b < lo) or (a > hi and b > hi):
            hits.append(("chainage range outside the project", m.group(0), _quote(text, m.start(), m.end())))
    for m in STATE_RE.finditer(text):
        if state_context(text, m.start(), m.end()):
            continue
        hits.append((f"another state named ({m.group(1)})", m.group(0), _quote(text, m.start(), m.end())))
    return hits


RANGE_SIGNAL = "chainage range outside the project"


def _t06(p, where: str, hits: list[tuple[str, str, str]]) -> Observation:
    lo, hi = config.PROJECT_EXTENT_DESIGN
    ex = sorted(a["anchor_from"] for a in config.DATUM_SEED if a["kind"] == "anchor" and a["from_datum"] == "EXISTING")
    fmt = lambda m: f"{m // 1000}+{m % 1000:03d}"
    ranges = [re.sub(r"\s+", " ", h[1]) for h in hits]
    return Observation(
        check_id="T-06", family="technical", status=FINDING,
        title=f"Text references a chainage outside the project: “{'”, “'.join(ranges)}” — {where}",
        summary=(" ".join(f"“{h[2]}”" for h in hits[:3])
                 + f" The project runs {fmt(lo)} to {fmt(hi)} (design) and {fmt(ex[0])} to {fmt(ex[-1])} "
                   f"(existing); the range lies outside both, so the data it introduces may "
                   f"belong to another project."),
        impact=P.CONTRACTUAL, base_priority=P.MAJOR, method="pattern", key=f"{p['doc_id']}:{p['page_no']}",
        detail=dict(hits=[dict(signal=s, matched=m, quote=q) for s, m, q in hits], project_design=[lo, hi]),
        evidence=[dict(doc_id=p["doc_id"], doc=p["doc"], page_no=p["page_no"], value=h[1], note=h[0],
                       confidence=1.0) for h in hits[:10]])


def run(con, case_id: str) -> list[Observation]:
    out = []
    n_pages = 0
    sheets: dict[str, dict] = {}     # drawing doc_id → {doc, pages, hits}
    for p in con.execute(
            "SELECT p.doc_id, p.page_no, p.kind, p.text, d.role, COALESCE(d.role_label, d.filename) doc FROM pages p"
            " JOIN documents d ON d.doc_id=p.doc_id WHERE d.case_id=? ORDER BY d.filename, p.page_no", (case_id,)):
        n_pages += 1
        hits = scan(p["text"] or "")
        if not hits:
            continue
        if p["role"] in DRAWING_ROLES:
            g = sheets.setdefault(p["doc_id"], dict(doc=p["doc"], pages=[], hits={}))
            g["pages"].append(p["page_no"])
            for h in hits:
                g["hits"].setdefault((h[0], h[1].upper()), (h, p["page_no"]))
            continue
        unit = "slide" if p["kind"] == "slide" else "p."
        where = f"{p['doc']} {unit} {p['page_no']}" if unit == "p." else f"{p['doc']} slide {p['page_no']}"
        others = sorted({n.upper() for n in NH_RE.findall(p["text"] or "") if n.upper() not in ("753B",)})
        # a chainage range outside the project in running technical text is a design-basis question (T-06);
        # one inside another project's title (another highway named, or title wording) stays template text
        if not others:
            tech = [h for h in hits if h[0] == RANGE_SIGNAL and not TITLE_RE.search(h[2])]
            if tech:
                out.append(_t06(p, where, tech))
                hits = [h for h in hits if h not in tech]
                if not hits:
                    continue
        signals = sorted({h[0] for h in hits})
        out.append(Observation(
            check_id="TPL-01", family="template", status=FINDING,
            title=f"Residual template text: {', '.join(signals)} — {where}",
            summary=" ".join(f"“{h[2]}”" for h in hits[:3])
                    + (f" Other highways named on the same {unit.rstrip('.')}: NH-{', NH-'.join(others)}." if others else ""),
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="pattern", key=f"{p['doc_id']}:{p['page_no']}",
            detail=dict(hits=[dict(signal=s, matched=m, quote=q) for s, m, q in hits], other_highways=others),
            evidence=[dict(doc_id=p["doc_id"], doc=p["doc"], page_no=p["page_no"], value=h[1], note=h[0],
                           confidence=1.0) for h in hits[:10]]))
    for doc_id, g in sheets.items():
        hits = list(g["hits"].values())
        signals = sorted({h[0] for h, _ in hits})
        pages = g["pages"]
        out.append(Observation(
            check_id="TPL-01", family="template", status=FINDING,
            title=f"Residual template text: {', '.join(signals)} on {len(pages)} sheets — {g['doc']}",
            summary=(f"Repeated across the drawing set ({', '.join(sorted({repr(h[1]) for h, _ in hits}))}). "
                     + " ".join(f"“{h[2]}”" for h, _ in hits[:2])),
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="pattern", key=f"{doc_id}:sheets",
            detail=dict(sheets=", ".join(f"p{n}" for n in pages),
                        hits=[dict(signal=h[0], matched=h[1], first_sheet=n, quote=h[2]) for h, n in hits]),
            evidence=[dict(doc_id=doc_id, doc=g["doc"], page_no=n, value=h[1], note=h[0], confidence=1.0)
                      for h, n in hits[:10]]))
    if n_pages and not out:
        out.append(Observation(check_id="TPL-01", family="template", status=PASS,
                               title=f"No residual template text on {n_pages} pages/slides",
                               summary="No placeholders, foreign chainage ranges or other states found.",
                               method="pattern", key="pass"))
    return out
