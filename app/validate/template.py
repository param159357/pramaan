"""Residual template text (CHK-24): text carried over from another project or never filled in.

TPL-01  an unfilled placeholder: '[plain/rolling]', '[ ]', 'XXX', '<insert …>'
TPL-01  also: a chainage range lying far outside this project, in both datums
TPL-01  also: another Indian state named as if it were this project's
TPL-02  the same signals on workbook sheets, plus a "Name of Work" title naming another project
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
from collections import Counter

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


# ---- TPL-02  the same signals on workbook sheets ---------------------------------------------------
# A workbook sheet has no page text in the store, so TPL-01 never saw one. A sheet copied in from another
# project shows itself the same ways a page does — a foreign state or chainage range — and one more: its
# 'Name of Work' title names another project and none of this one's identifiers.

PROJECT_MARKERS = re.compile(r"753\s*B|Netrang|Dediapada|Sagbara", re.I)
WORK_TITLE = re.compile(r"(?i)\bname of work\b|consultancy services|preparation of (?:the )?(?:dpr|detailed project)|"
                        r"^\s*construction of .{0,200}\b(?:section|km\.?|state of|NH)\b")
TITLE_ROWS = 8
REF_RE = re.compile(r"(?:'([^']+)'|([A-Za-z0-9_.()\- ]+))!\$?([A-Z]{1,3})\$?(\d+)(:\$?[A-Z]{1,3}\$?\d+)?")


def _sheet_strings(rows: list[tuple]) -> list[tuple[str, str]]:
    """(cell, text) for every text cell, first occurrence of each text only."""
    from app.validate.consistency import col_letter
    seen, out = set(), []
    for r, vals in rows:
        for j, v in enumerate(vals):
            if isinstance(v, str) and v.strip() and not v.strip().startswith("#") and v not in seen:
                seen.add(v)
                out.append((f"{col_letter(j)}{r}", v))
    return out


def formula_refs(path: str) -> dict[str, list[str]]:
    """sheet → ['Other!C33>D20', …]: the formula cells elsewhere in the workbook that read it, and the cell read."""
    import openpyxl
    out: dict[str, list[str]] = {}
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    v = c.value
                    if not (isinstance(v, str) and v.startswith("=") and "!" in v):
                        continue
                    for a, b, col, row, rng in REF_RE.findall(v):
                        name = (a or b).strip().lstrip("+=-*/(,")
                        if name and name != ws.title:
                            lst = out.setdefault(name, [])
                            ref = f"{ws.title}!{c.coordinate}>{col}{row}{':range' if rng else ''}"
                            if ref not in lst:
                                lst.append(ref)
    finally:
        wb.close()
    return out


def _refs_text(refs: list[str], kinds: dict[str, str]) -> str:
    """refs are 'Reader!C33>D20'; kinds maps each ref to 'number' / 'text' / 'empty' (the value read)."""
    if not refs:
        return "No formula elsewhere in the workbook reads it."
    by_sheet: dict[str, list[str]] = {}
    for r in refs:
        s, c = r.split(">")[0].rsplit("!", 1)
        if c not in by_sheet.setdefault(s, []):
            by_sheet[s].append(c)
    n = sum(len(v) for v in by_sheet.values())
    k = Counter(kinds.get(r, "unknown") for r in refs)
    kind_txt = ", ".join(f"{v} {kk}" for kk, v in sorted(k.items()))
    return (f"Read by {n} formula cell{'s' if n > 1 else ''} elsewhere ({kind_txt} value{'s' if len(refs) > 1 else ''} read): "
            + "; ".join(f"'{s}' {', '.join(cs[:6])}{' …' if len(cs) > 6 else ''}" for s, cs in by_sheet.items()) + ".")


def sheet_hits(strings: list[tuple[str, str]]) -> list[tuple[str, str, str, str]]:
    """(signal, matched, cell, quote) for one sheet's text cells."""
    # a title: 'Name of Work …' anywhere in the first rows, or a long line in column A of the first rows
    # (item descriptions — 'Construction of embankment …' — sit in later columns of BOQ rows)
    titles = [(c, t) for c, t in strings if int(re.sub(r"\D", "", c)) <= TITLE_ROWS and len(t) > 60
              and (re.match(r"(?i)\s*name of work", t) or (re.fullmatch(r"A[1-3]", c) and WORK_TITLE.search(t)))]
    hits = []
    for c, t in titles:
        if not PROJECT_MARKERS.search(t):
            hits.append(("title names another project", flat_title(t), c, flat_title(t)[:240]))
    for c, t in strings:
        for sig, matched, q in scan(t):
            hits.append((sig, matched, c, q))
    return hits


def tpl02(con, case_id: str) -> list[Observation]:
    from app.validate.consistency import col_letter, workbook
    out = []
    n_sheets = 0
    for d in con.execute("SELECT doc_id, path, kind, COALESCE(role_label, filename) doc FROM documents"
                         " WHERE case_id=? AND kind='xlsx' ORDER BY filename", (case_id,)).fetchall():
        d = dict(d)
        wb = workbook(d)
        if not wb:
            continue
        groups: dict[tuple, dict] = {}
        for sheet, rows in wb.items():
            n_sheets += 1
            strings = _sheet_strings(rows)
            hits = sheet_hits(strings)
            if not hits:
                continue
            nh = sorted({n.upper() for _, t in strings for n in NH_RE.findall(t)} - {"753B"},
                        key=lambda s: (len(s), s))
            # sheets copied together share a title: one observation per foreign title, else per sheet
            key = next((("title", h[1]) for h in hits if h[0] == "title names another project"), ("sheet", sheet))
            g = groups.setdefault(key, dict(sheets=[], hits=[], nh=set()))
            g["sheets"].append(sheet)
            g["hits"] += [(sheet,) + h for h in hits]
            g["nh"] |= set(nh)
        if not groups:
            continue
        refs = formula_refs(d["path"])
        for key, g in groups.items():
            sheets = g["sheets"]
            sigs = sorted({h[1] for h in g["hits"]})
            ref_list = [r for s in sheets for r in refs.get(s, []) if r.split(">")[0].rsplit("!", 1)[0] not in sheets]
            kinds = {}
            for s in sheets:
                cells = {f"{col_letter(j)}{r}": v for r, vals in wb[s] for j, v in enumerate(vals)}
                for r in refs.get(s, []):
                    v = cells.get(r.split(">")[1])
                    kinds[r] = "range" if r.endswith(":range") else ("number" if isinstance(v, (int, float)) else "empty" if v in (None, "")
                                else "error" if str(v).startswith("#") else "text")
            # one step further: do the sheets that read it feed the RECAP?
            readers = sorted({r.split(">")[0].rsplit("!", 1)[0] for r in ref_list})
            to_recap = {s: sorted({r.split(">")[0] for r in refs.get(s, []) if r.upper().startswith("RECAP")})
                        for s in readers}
            recap_txt = "; ".join(f"'{s}' is itself read by {', '.join(v[:4])}" for s, v in to_recap.items() if v)
            one_per_cell, seen = [], set()
            for h in g["hits"]:
                if (h[0], h[3]) not in seen:
                    seen.add((h[0], h[3]))
                    one_per_cell.append(h)
            summary = ("; ".join(f"'{s}' {c}: “{q}”" for s, sig, m, c, q in one_per_cell[:4])
                       + (f". Other highways named on the sheet: NH-{', NH-'.join(sorted(g['nh'], key=lambda s: (len(s), s)))}"
                          if g["nh"] else "")
                       + ". " + _refs_text(ref_list, kinds) + (f" {recap_txt}." if recap_txt else "")
                       + " Whether any priced figure depends on this sheet is the question to put to the consultant.")
            out.append(Observation(
                check_id="TPL-02", family="template", status=FINDING,
                title=f"Workbook sheet{'s' if len(sheets) > 1 else ''} from another project: {', '.join(sigs)} — "
                      f"{d['doc']} '{', '.join(sheets)}'",
                summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, method="pattern",
                key=f"{d['doc_id']}:{'|'.join(sheets)}",
                detail=dict(sheets=sheets, hits=[dict(sheet=s, signal=sig, matched=m, cell=c, quote=q)
                                                 for s, sig, m, c, q in g["hits"][:12]],
                            other_highways=sorted(g["nh"]), read_by=ref_list[:40]),
                evidence=[dict(doc_id=d["doc_id"], doc=d["doc"], sheet=s, cell=c, value=m, note=sig, confidence=1.0)
                          for s, sig, m, c, q in g["hits"][:10]]))
    if n_sheets and not out:
        out.append(Observation(check_id="TPL-02", family="template", status=PASS,
                               title=f"No residual template text on {n_sheets} workbook sheets",
                               summary="No foreign titles, chainage ranges or states found.", method="pattern",
                               key="pass"))
    return out


def flat_title(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip()


def run(con, case_id: str) -> list[Observation]:
    return run_pages(con, case_id) + tpl02(con, case_id)


def run_pages(con, case_id: str) -> list[Observation]:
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
