"""Schedule-validation checks (R-family): one fact, stated in two or more places, stated differently.

Every check here was verified against the source documents before it was built (docs/R_CHECKS_VERIFIED.md).
Where the audit's expected figure did not survive verification, the check reports what the documents say.

R-02  Terrain class: the text documents vs the cost-estimate TCS sheet (which contradicts its own summary).
R-03  Proposed minor-bridge count across the DPR, Schedule B, the PATSC deck and the priced workbook sheet.
R-04  Existing structures: Schedule A's §10 totals vs its own §8/§9 tables vs the DPR / PATSC.
R-05  Project extent: the end chainage stated as 172+900 in one place and 172+898 in another.
R-07  Survey chainage vs survey coordinates (DPR traffic-survey table, projected onto the KMZ alignment).
R-08  Axle-load survey location: where the survey that gives the design VDF was taken.
R-09  LVUP chainage and skew: Schedule B §2.9.3 vs DPR Table 6-11 (the drawings as a third reading).
R-10  One structure, two chainages inside one document (major bridges in Schedule B).
R-11  Curve TCS assignment in the Curve Report's REF1 sheet vs the issued TCS Schedule (DEMO 3, step 1).
R-14  One TCS segment, two start chainages inside Schedule B (TCS-13A: 148+250 vs 148+500).
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from app import config
from app.model.datum import DatumMap
from app.model.normalise import (CH_ROW, CH_TEXT, DATE_DMY, DATE_ORDINAL, ch_metres, format_chainage, nc,
                                 norm_tcs)
from app.observe import guidance as G
from app.observe import priority as P
from app.observe.observation import FINDING, NOTE, PASS, UNEVALUABLE, Observation

# Chainage patterns come from app.model.normalise: CH (free text) for searching prose; CH_ROW wherever the
# position already says "this is a chainage" (a table row after its serial, a '(CH. …)' label), so a row
# printing 'Ch.136/320' or '136.320' is read like '136+320'.
CH = CH_TEXT
CH_RE = re.compile(r"\b" + CH + r"\b")


# ---- shared reads -----------------------------------------------------------------------------

def _docs(con, case_id: str) -> dict[str, dict]:
    """role → {doc_id, doc, path, kind} (first document of each role)."""
    out: dict[str, dict] = {}
    for r in con.execute("SELECT doc_id, role, path, kind, COALESCE(role_label, filename) doc FROM documents"
                         " WHERE case_id=? ORDER BY filename", (case_id,)):
        out.setdefault(r["role"], dict(r))
    return out


def _pages(con, case_id: str, role: str) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT p.doc_id, p.page_no, p.kind, p.text, COALESCE(d.role_label, d.filename) doc FROM pages p"
        " JOIN documents d ON d.doc_id=p.doc_id WHERE d.case_id=? AND d.role=? ORDER BY p.page_no",
        (case_id, role))]


def flat(s: str | None) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def ch(a: str, b: str) -> int:
    return ch_metres(a, b)


def fmt(m: float) -> str:
    return format_chainage(int(round(m)))


def quote(text: str, start: int, end: int, pad: int = 80) -> str:
    a, b = max(0, start - pad), min(len(text), end + pad)
    return ("…" if a else "") + flat(text[a:b]) + ("…" if b < len(text) else "")


def page_ev(p: dict, value, note: str) -> dict:
    return dict(doc_id=p["doc_id"], doc=p["doc"], page_no=p["page_no"], value=value, note=note, confidence=1.0)


def cell_ev(d: dict, sheet: str, cell: str, value, note: str) -> dict:
    return dict(doc_id=d["doc_id"], doc=d["doc"], sheet=sheet, cell=cell, value=value, note=note, confidence=1.0)


@lru_cache(maxsize=4)
def _workbook(path: str, mtime: float) -> dict[str, list[tuple]]:
    """sheet → rows of (row_no, [values]) with cached values. Read once per run for every check here."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return {ws.title: [(i, list(r)) for i, r in enumerate(ws.iter_rows(values_only=True), 1)]
                for ws in wb.worksheets}
    finally:
        wb.close()


def workbook(d: dict | None) -> dict[str, list[tuple]] | None:
    if not d or not d.get("path") or not Path(d["path"]).exists():
        return None
    p = Path(d["path"])
    return _workbook(str(p), p.stat().st_mtime)


def col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


# ---- R-05  Project extent ---------------------------------------------------------------------

def extent_statements(text: str, start_ch: int) -> list[tuple[int, int, int]]:
    """(end chainage, match start, match end) for every 'start … end' range that begins at the project start.
    A page number or '(GJ/MH Border)' may sit between the two chainages; another chainage may not."""
    a, b = divmod(start_ch, 1000)
    pat = re.compile(rf"\b{a}\s*\+\s*{b:03d}\b((?:(?!\d{{3}}\s*\+\s*\d{{3}}).){{0,60}}?)\b{CH}\b", re.S)
    out = []
    for m in pat.finditer(text):
        end = ch(m.group(2), m.group(3))
        if end - start_ch > 40_000:         # a project-length range, not a local one
            out.append((end, m.start(), m.end()))
    return out


def r05(con, case_id: str) -> list[Observation]:
    start = config.PROJECT_EXTENT_DESIGN[0]
    found: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(list))   # end → doc → [(p, quote)]
    for d in _docs(con, case_id).values():
        if d["kind"] not in ("pdf", "pptx"):
            continue
        for p in _pages(con, case_id, d["role"]):
            t = p["text"] or ""
            for end, s, e in extent_statements(t, start):
                found[end][p["doc"]].append((p, quote(t, s, e, 60)))
    kmz_last = con.execute("SELECT MAX(CAST(value_norm AS INTEGER)) FROM assertions WHERE case_id=? AND"
                           " entity_type='ALIGNMENT_MARKER' AND attribute='chainage'", (case_id,)).fetchone()[0]
    if not found:
        return [Observation(check_id="R-05", family="reconciliation", status=UNEVALUABLE,
                            title="Project extent: no 'start to end' statement found", summary="", key="r05")]
    ends = sorted(found)
    tally = {fmt(e): {doc: len({p["page_no"] for p, _ in v}) for doc, v in sorted(found[e].items())} for e in ends}
    if len(ends) == 1:
        return [Observation(check_id="R-05", family="reconciliation", status=PASS,
                            title=f"Project extent stated as {fmt(start)} to {fmt(ends[0])} everywhere",
                            summary=f"{sum(sum(v.values()) for v in tally.values())} pages.", datum="DESIGN",
                            key="r05", detail=dict(statements=tally))]
    # the majority value is the one the contract schedules print; the others are listed against it
    weight = {e: sum(len(v) for v in found[e].values()) for e in ends}
    main = max(ends, key=lambda e: weight[e])
    others = [e for e in ends if e != main]

    def where(e):
        return "; ".join(f"{doc} ({n} page{'s' if n > 1 else ''})" for doc, n in tally[fmt(e)].items())
    evid = []
    for e in others + [main]:
        for doc, v in found[e].items():
            p, q = v[0]
            evid.append(page_ev(p, q, f"end chainage {fmt(e)}"))
    lengths = {e: (e - start) / 1000 for e in ends}
    summary = (f"The project end is printed as {fmt(main)} on {weight[main]} pages — {where(main)} — and as "
               + ", ".join(f"{fmt(e)} on {weight[e]} pages — {where(e)}" for e in others)
               + f". Lengths: " + " vs ".join(f"{lengths[e]:.3f} km" for e in [main] + others) + ". "
               + (f"The alignment KMZ's last chainage marker is {fmt(kmz_last)}. " if kmz_last else "")
               + "A 2 m difference does not move any quantity materially, but the contract extent should be "
                 "stated one way.")
    return [Observation(
        check_id="R-05", family="reconciliation", status=FINDING,
        title=f"Project extent stated two ways: {fmt(start)} to {fmt(main)} vs {fmt(start)} to "
              f"{', '.join(fmt(e) for e in others)}",
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="exact",
        datum="DESIGN", cites_chainage=True, key="r05",
        detail=dict(statements=tally, kmz_last_marker=fmt(kmz_last) if kmz_last else None,
                    difference_m=[abs(e - main) for e in others]),
        evidence=evid)]


# ---- R-08  Axle-load survey location -----------------------------------------------------------

AXLE_STMT = [
    # 'Axle load surveys were conducted Ch. 121+150 near Sagbara town'
    re.compile(r"axle\s+load\s+surveys?\s+(?:was|were)\s+conducted\s+(?:at\s+)?(?:Ch\.?\s*" + CH + r"\s+)?"
               r"near\s+([A-Z][a-z]+)", re.I),
    # 'The axle load survey for the present project was conducted near Netrang.'
    re.compile(r"axle\s+load\s+survey\s+for\s+the\s+present\s+project\s+was\s+conducted\s+(?:at\s+)?"
               r"(?:Ch\.?\s*" + CH + r"\s+)?near\s+([A-Z][a-z]+)", re.I),
]
VDF_TABLE = re.compile(r"(?:Summary of Vehicle Damage Factors|Calculated Vehicle Damage Factor)\s+"
                       r"(?:Multi\s+)?Location\s+.{0,60}?\bNear\s+([A-Z][a-z]+)", re.I | re.S)
SURVEY_DATE = re.compile(r"on\s+" + DATE_ORDINAL, re.I)


def axle_statements(text: str) -> list[tuple[str, int | None, int, int, str]]:
    """(place, chainage or None, start, end, kind) for every statement of where the axle-load survey was taken."""
    out = []
    for pat in AXLE_STMT:
        for m in pat.finditer(text):
            c = ch(m.group(1), m.group(2)) if m.group(1) else None
            out.append((m.group(3).title(), c, m.start(), m.end(), "text"))
    for m in VDF_TABLE.finditer(text):
        out.append((m.group(1).title(), None, m.start(), m.end(), "VDF table"))
    return out


def r08(con, case_id: str) -> list[Observation]:
    stmts = []
    for role in ("DPR", "PAVEMENT", "TRAFFIC"):
        for p in _pages(con, case_id, role):
            t = flat(p["text"])
            for place, c, s, e, kind in axle_statements(t):
                if "...." in t[max(0, s - 10):e]:          # table of contents
                    continue
                d = SURVEY_DATE.search(t, e, e + 160)
                stmts.append(dict(p=p, place=place, ch=c, kind=kind, quote=quote(t, s, e, 70),
                                  date=" ".join(d.groups()) if d else None))
    if not stmts:
        return [Observation(check_id="R-08", family="reconciliation", status=UNEVALUABLE,
                            title="Axle-load survey location: no statement found", summary="", key="r08")]
    places = Counter(s["place"] for s in stmts)
    if len(places) == 1:
        return [Observation(check_id="R-08", family="reconciliation", status=PASS,
                            title=f"Axle-load survey location stated consistently: near {stmts[0]['place']}",
                            summary=f"{len(stmts)} statements.", key="r08")]
    main = places.most_common(1)[0][0]
    odd = [s for s in stmts if s["place"] != main]
    same = [s for s in stmts if s["place"] == main]
    # the other documents' chainage for the main place: the traffic report's count station of that name
    main_ch, main_ch_ev = None, None
    for p in _pages(con, case_id, "TRAFFIC"):
        t = flat(p["text"])
        m = re.search(rf"LOCATION\s+\d\s*[–-]\s*Near\s+{main}\s+\w+\s*\(CH\.?\s*{CH_ROW}\)", t, re.I)
        if m and "...." not in t[m.end():m.end() + 8]:
            main_ch, main_ch_ev = ch(m.group(1), m.group(2)), page_ev(p, quote(t, m.start(), m.end(), 20),
                                                                       f"traffic count station near {main}")
            break
    odd_ch = next((s["ch"] for s in odd if s["ch"]), None)
    # the DPR's own survey-location table: which survey sits at the odd chainage, and on which date
    od_rows = []
    for p in _pages(con, case_id, "DPR"):
        t = flat(p["text"])
        for m in re.finditer(r"\bOD\s+(21\.\d+)\s+(73\.\d+)\s+Near\s+([A-Z][a-z]+)\s+" + CH_ROW + r"\s+(" + nc(DATE_DMY) + ")", t):
            od_rows.append(dict(place=m.group(3), ch=fmt(ch(m.group(4), m.group(5))), date=m.group(6),
                                page=p["page_no"], quote=quote(t, m.start(), m.end(), 0), p=p))
    # where the VDF from this survey is used: the multi-axle VDF value, the MSA figure and the design traffic
    vdf_val = None
    for s in same:
        if s["kind"] == "VDF table":
            m = re.search(r"Near\s+\w+\s+(?:Both\s+)?([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)",
                          flat(s["p"]["text"]))
            if m:
                vdf_val = m.group(5)
                break
    # the design MSA the DPR states, so the pages that carry it can be found
    msa = None
    for p in _pages(con, case_id, "DPR"):
        m = re.search(r"Projected Traffic Load on Project Road in MSA(?!\s*\.{3}).{0,250}?\b(\d{2,3}\.\d{2})\b",
                      flat(p["text"]))
        if m:
            msa = m.group(1)
            break
    uses = []
    for role in ("DPR", "PAVEMENT"):
        for p in _pages(con, case_id, role):
            t = flat(p["text"])
            if t.count("....") > 3:
                continue
            tags = []
            if re.search(r"Vehicle Damage Factors? as per Axle Load Survey", t, re.I) and vdf_val and vdf_val[:4] in t:
                tags.append(f"VDF table (multi-axle {vdf_val[:4]})")
            if re.search(r"\bVDF\s+0\.02\b", t):
                tags.append("traffic projection multiplies by the VDF row")
            if msa and re.search(rf"\b{re.escape(msa)}\b", t) and re.search(r"MSA|Million Standard Axles|Total C", t):
                tags.append(f"{msa} MSA")
            m = re.search(r"Design Traffic is considered as (\d+) MSA for Main Carriageway", t)
            if m:
                tags.append(f"design traffic {m.group(1)} MSA for the main carriageway")
            if tags:
                uses.append(dict(doc=p["doc"], page=p["page_no"], use="; ".join(tags), p=p))
    dist = abs(main_ch - odd_ch) if main_ch and odd_ch else None
    o = odd[0]
    title = (f"Axle-load survey location: {o['p']['doc']} says Ch. {fmt(o['ch']) + ' ' if o['ch'] else ''}near "
             f"{o['place']}; {len({s['p']['doc'] for s in same})} other documents say near {main}"
             + (f" (CH. {fmt(main_ch)}) — {dist / 1000:.1f} km apart" if dist else ""))
    use_txt = "; ".join(f"{u['doc']} p{u['page']}: {u['use']}" for u in uses)
    od_txt = "; ".join(f"OD survey near {r['place']} at {r['ch']} on {r['date']}" for r in od_rows)
    summary = (f"“{o['quote']}” ({o['p']['doc']} p{o['p']['page_no']}). Every other statement — "
               + "; ".join(f"{s['p']['doc']} p{s['p']['page_no']} ({s['kind']}{', ' + s['date'] if s['date'] else ''})"
                           for s in same[:6])
               + f" — puts the survey near {main}."
               + (f" The Traffic Survey Report's count station there is CH. {fmt(main_ch)}." if main_ch else "")
               + (f" The DPR's own survey table lists {od_txt}: the DPR's axle-load chainage is the Sagbara-side OD "
                  f"survey's, while the axle-load sheets are dated 22–23 April." if od_rows else "")
               + (f" The VDF from this survey is the design input: {use_txt}." if uses else "")
               + " Which location the survey was actually taken at decides whether the VDF represents the "
                 "section the pavement is designed for.")
    evid = [page_ev(o["p"], o["quote"], f"near {o['place']}")]
    evid += [page_ev(s["p"], s["quote"], f"near {s['place']}") for s in same[:5]]
    if main_ch_ev:
        evid.append(main_ch_ev)
    evid += [page_ev(r["p"], r["quote"], "DPR survey-location table") for r in od_rows]
    evid += [page_ev(u["p"], u["use"], "uses the survey's VDF") for u in uses[:6]]
    return [Observation(
        check_id="R-08", family="reconciliation", status=FINDING, title=title, summary=summary,
        impact=P.CONTRACTUAL, base_priority=P.MAJOR, severity=G.MAJOR, method="exact", key="r08",
        detail=dict(statements=[dict(doc=s["p"]["doc"], page=s["p"]["page_no"], place=s["place"],
                                     chainage=fmt(s["ch"]) if s["ch"] else None, kind=s["kind"], date=s["date"],
                                     quote=s["quote"]) for s in stmts],
                    traffic_station=fmt(main_ch) if main_ch else None, distance_m=dist,
                    dpr_od_rows=[{k: v for k, v in r.items() if k != "p"} for r in od_rows],
                    vdf_used_in=[{k: v for k, v in u.items() if k != "p"} for u in uses]),
        evidence=evid)]


# ---- R-02  Terrain -----------------------------------------------------------------------------

TERRAIN_TXT = re.compile(r"(?:\bTerrain\s+|passes\s+through\s+|through\s+)"
                         r"(plain\s*(?:and|&)\s*rolling|rolling|plain)(?:\s+terrain)?\b", re.I)
ROLLING_TXT = re.compile(r"\b(plain\s*(?:and|&)\s*rolling|rolling)\s+terrain\b", re.I)


def terrain_label(s: str) -> str:
    s = s.lower()
    return "Plain and Rolling" if "plain" in s and "rolling" in s else s.title()


def terrain_statements(text: str) -> list[tuple[str, int, int]]:
    out, seen = [], []
    for pat in (TERRAIN_TXT, ROLLING_TXT):
        for m in pat.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in seen) or "[" in text[max(0, m.start() - 2):m.start()]:
                continue
            seen.append((m.start(), m.end()))
            out.append((terrain_label(m.group(1)), m.start(), m.end()))
    return out


def workbook_terrain(rows: list[tuple]) -> list[dict]:
    """Every 'Terrain' column block in a sheet: header cell, the values under it, and (if present) the
    From/To chainage columns of the same block."""
    blocks = []
    for i, (r, vals) in enumerate(rows):
        for j, v in enumerate(vals):
            if not (isinstance(v, str) and re.fullmatch(r"\s*Terrain(?:\s+Classification)?\s*", v, re.I)):
                continue
            hdr = {k: str(x).strip().lower() for k, x in enumerate(vals) if isinstance(x, str)}
            sub = {k: str(x).strip().lower() for k, x in enumerate(rows[i + 1][1]) if isinstance(x, str)} \
                if i + 1 < len(rows) else {}
            f_col = next((k for k, x in sub.items() if x == "from"), None)
            t_col = next((k for k, x in sub.items() if x == "to"), None)
            values, chs, first, last = [], [], None, None
            for r2, v2 in rows[i + 1:]:
                cell = v2[j] if j < len(v2) else None
                if cell is None:
                    if values and all(x is None for x in v2[:j + 1]):
                        break
                    continue
                if not isinstance(cell, str) or not re.search(r"plain|rolling|hill|mountain", cell, re.I):
                    if values:
                        break
                    continue
                values.append(cell.strip())
                first = first or r2
                last = r2
                if f_col is not None and t_col is not None:
                    a, b = v2[f_col], v2[t_col]
                    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                        chs.append((a, b))
            if values:
                blocks.append(dict(header_row=r, col=col_letter(j), header=v.strip(), values=Counter(values),
                                   rows=(first, last), chainage=(min(a for a, _ in chs), max(b for _, b in chs))
                                   if chs else None, other_headers=sorted(hdr.values())))
    return blocks


def r02(con, case_id: str) -> list[Observation]:
    docs = _docs(con, case_id)
    text_stmts = []
    for role in ("DPR", "SCHEDULE_A", "SCHEDULE_B", "SCHEDULE_D", "PATSC"):
        for p in _pages(con, case_id, role):
            t = flat(p["text"])
            if t.count("....") > 3:
                continue
            for lab, s, e in terrain_statements(t):
                text_stmts.append(dict(p=p, label=lab, quote=quote(t, s, e, 60)))
    wb = workbook(docs.get("COST_ESTIMATE"))
    blocks = []
    if wb:
        for sheet, rows in wb.items():
            for b in workbook_terrain(rows):
                b["sheet"] = sheet
                blocks.append(b)
    if not text_stmts or not blocks:
        return [Observation(check_id="R-02", family="reconciliation", status=UNEVALUABLE,
                            title="Terrain class: text statements or the workbook terrain column not found",
                            summary="", key="r02")]
    txt = Counter(s["label"] for s in text_stmts)
    plain_only = [b for b in blocks if set(b["values"]) == {"Plain"}]
    if not plain_only:
        return [Observation(check_id="R-02", family="reconciliation", status=PASS,
                            title="Terrain class: the workbook agrees with the text documents",
                            summary=f"Text: {dict(txt)}; workbook: {[dict(b['values']) for b in blocks]}", key="r02")]
    seg = max(plain_only, key=lambda b: sum(b["values"].values()))
    own = [b for b in blocks if b["sheet"] == seg["sheet"] and b is not seg]
    n = sum(seg["values"].values())
    by_doc = defaultdict(set)
    for s in text_stmts:
        by_doc[(s["p"]["doc"], s["label"])].add(s["p"]["page_no"])
    txt_list = "; ".join(f"{doc}: “{lab}” (p{', p'.join(map(str, sorted(pg)))})" for (doc, lab), pg in sorted(by_doc.items()))
    own_txt = "; ".join(f"{b['header']} column {b['col']} rows {b['rows'][0]}–{b['rows'][1]}: "
                        + ", ".join(f"{v} ×{k}" for v, k in b["values"].items()) for b in own)
    rng = (f" Its rows run {fmt(seg['chainage'][0])} to {fmt(seg['chainage'][1])}, the segmentation R-01 finds shares no "
           f"boundary with the issued TCS Schedule, so this column is not a terrain classification of this "
           f"project's segments.") if seg.get("chainage") else ""
    summary = (f"The text documents say {', '.join(sorted(txt))}: {txt_list}. The cost estimate's '{seg['sheet']}' "
               f"sheet classifies all {n} of its {n} segment rows as “Plain” ({seg['header']}, column {seg['col']}, "
               f"rows {seg['rows'][0]}–{seg['rows'][1]})."
               + (f" The same sheet's own summary says otherwise — {own_txt}." if own else "") + rng
               + " No document reads the project as plain only.")
    evid = [page_ev(s["p"], s["quote"], s["label"]) for s in text_stmts[:6]]
    evid.append(cell_ev(docs["COST_ESTIMATE"], seg["sheet"], f"{seg['col']}{seg['rows'][0]}:{seg['col']}{seg['rows'][1]}",
                        f"Plain ×{n}", "segment terrain column"))
    for b in own:
        evid.append(cell_ev(docs["COST_ESTIMATE"], b["sheet"], f"{b['col']}{b['rows'][0]}:{b['col']}{b['rows'][1]}",
                            ", ".join(f"{v} ×{k}" for v, k in b["values"].items()), "same sheet, summary block"))
    detail = dict(text=[dict(doc=s["p"]["doc"], page=s["p"]["page_no"], label=s["label"], quote=s["quote"])
                        for s in text_stmts],
                  workbook=[dict(sheet=b["sheet"], header=b["header"], col=b["col"], rows=list(b["rows"]),
                                 values=dict(b["values"]),
                                 chainage=[fmt(x) for x in b["chainage"]] if b.get("chainage") else None)
                            for b in blocks])
    if own and not any(set(b["values"]) == {"Plain"} for b in own):
        # the 'Plain' rows belong to a sheet whose own summary reads Plain & Rolling and whose segmentation is not
        # this project's (R-01): no source of this project calls it plain, so there is no terrain discrepancy to
        # report — the sheet itself is R-01's question
        return [Observation(
            check_id="R-02", family="reconciliation", status=NOTE,
            title=f"Terrain: every source reads {', '.join(sorted(txt))}; the {n} “Plain” rows of the cost estimate's "
                  f"'{seg['sheet']}' sheet are contradicted by that sheet's own summary and are not this project's "
                  f"segments (R-01)",
            summary=summary, key="r02", detail=detail, evidence=evid)]
    return [Observation(
        check_id="R-02", family="reconciliation", status=FINDING,
        title=f"Terrain: “Plain and Rolling” in the text documents vs {n}/{n} “Plain” rows in the cost estimate's "
              f"'{seg['sheet']}' sheet" + (" — which its own summary contradicts" if own else ""),
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="exact", key="r02",
        detail=dict(text=[dict(doc=s["p"]["doc"], page=s["p"]["page_no"], label=s["label"], quote=s["quote"])
                          for s in text_stmts],
                    workbook=[dict(sheet=b["sheet"], header=b["header"], col=b["col"], rows=list(b["rows"]),
                                   values=dict(b["values"]),
                                   chainage=[fmt(x) for x in b["chainage"]] if b.get("chainage") else None)
                              for b in blocks]),
        evidence=evid)]


# ---- R-03  Proposed minor-bridge count ---------------------------------------------------------

def minor_bridge_counts(text: str) -> list[dict]:
    """Every printed count of minor bridges on a page, labelled existing / proposed where the page says so."""
    out = []
    pats = [
        # DPR Table 6-8, in the header order the page prints: Minor Bridge | Retain | Widening | Reconstruction |
        # New Construction | Total. The total counts the bridges kept as they are; proposed = total less retained.
        (r"\bMinor Bridge\s+(\d+|-)\s+(\d+|-)\s+(\d+|-)\s*(?:Nos\.)?\s+(\d+|-)\s*(?:Nos\.)?\s+(\d+)\s*Nos\.",
         lambda m: dict(state="proposed",
                        count=int(m.group(5)) - (int(m.group(1)) if m.group(1).isdigit() else 0),
                        total_incl_retained=int(m.group(5)),
                        parts=dict(retain=m.group(1), widening=m.group(2), reconstruction=m.group(3),
                                   new=m.group(4)))),
        # DPR salient features: 'Minor Bridges (Nos.) 21 26' (current road, proposed)
        (r"\bMinor Bridges \(Nos\.\)\s+(\d+)\s+(\d+)\b",
         lambda m: dict(state="proposed", count=int(m.group(2)), existing=int(m.group(1)))),
        # DPR key features, column-shifted: '26 Nos. 10 Minor Bridges (Incl. …'
        (r"\b(\d+)\s+Nos\.\s+\d+\s+Minor Bridges\s+\(Incl", lambda m: dict(state="proposed", count=int(m.group(1)))),
        # PATSC: 'Minor Bridges | Total = 26 Nos. | Reconstruction = 19 Nos. New Construction = 07 Nos.'
        (r"\bMinor Bridges\s*\|\s*Total\s*=\s*(\d+)\s*Nos\.(?:\s*\|\s*Reconstruction\s*=\s*(\d+)\s*Nos\.\s*New "
         r"Construction\s*=\s*(\d+))?",
         lambda m: dict(state="proposed", count=int(m.group(1)),
                        parts=dict(reconstruction=m.group(2), new=m.group(3)) if m.group(2) else None)),
        # Schedule B summary table: '3 Minor Bridge 26 -'
        (r"\b\d+\s+Minor Bridge\s+(\d+)\s+-", lambda m: dict(state="proposed", count=int(m.group(1)))),
        # existing: 'Minor Bridge = 21 Nos.' / 'Minor Bridges = 21 Nos.' / '(d) No. of Minor Bridges 20'
        (r"\bMinor Bridges?\s*=\s*(\d+)\s*Nos\.", lambda m: dict(state="existing", count=int(m.group(1)))),
        (r"\bNo\.\s*of\s+Minor\s+Bridges\s+(\d+)\b", lambda m: dict(state="existing", count=int(m.group(1)))),
    ]
    taken: list[tuple[int, int]] = []
    for pat, mk in pats:                         # earlier patterns win where two read the same words
        for m in re.finditer(pat, text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            d = mk(m)
            d.update(start=m.start(), end=m.end())
            out.append(d)
    return out


def workbook_minor_bridges(wb: dict) -> list[dict]:
    """Per structure sheet (name says bridge / structure): rows whose type column says 'Minor Bridge' and
    their chainage range. Side lists in other sheets (e.g. structure deductions in an earthwork sheet)
    are not structure counts and are not read."""
    out = []
    for sheet, rows in wb.items():
        if not re.search(r"(?i)bridge|\bstr\b|structure", sheet):
            continue
        hits, chs = [], []
        for r, vals in rows:
            for j, v in enumerate(vals):
                if isinstance(v, str) and v.strip().lower() == "minor bridge":
                    hits.append(r)
                    nums = [x for x in vals[:j] if isinstance(x, (int, float)) and 1_000 <= x <= 400_000]
                    if nums:
                        chs.append(nums[0])
                    break
        if hits:
            out.append(dict(sheet=sheet, n=len(hits), rows=(hits[0], hits[-1]),
                            chainage=(min(chs), max(chs)) if chs else None))
    return out


def r03(con, case_id: str) -> list[Observation]:
    docs = _docs(con, case_id)
    stmts = []
    for role in ("DPR", "SCHEDULE_B", "PATSC", "SCHEDULE_A"):
        for p in _pages(con, case_id, role):
            t = flat(p["text"])
            for d in minor_bridge_counts(t):
                d.update(p=p, quote=quote(t, d["start"], d["end"], 40))
                stmts.append(d)
    wb = workbook(docs.get("COST_ESTIMATE"))
    wsheets = workbook_minor_bridges(wb) if wb else []
    lo, hi = config.PROJECT_EXTENT_DESIGN
    inside = [s for s in wsheets if s["chainage"] and lo - 1_000 <= s["chainage"][0] and s["chainage"][1] <= hi + 1_000]
    outside = [s for s in wsheets if s["chainage"] and not (lo - 1_000 <= s["chainage"][0] and s["chainage"][1] <= hi + 1_000)]
    prop = [s for s in stmts if s["state"] == "proposed"]
    if not prop:
        return [Observation(check_id="R-03", family="reconciliation", status=UNEVALUABLE,
                            title="Minor-bridge count: no proposed count found", summary="", key="r03")]
    readings = [(s["p"]["doc"], f"p{s['p']['page_no']}", s["count"], s) for s in prop]
    readings += [("Cost Estimate", f"'{w['sheet']}' rows {w['rows'][0]}–{w['rows'][1]}", w["n"], w) for w in inside]
    counts = Counter(c for _, _, c, _ in readings)
    if len(counts) == 1:
        return [Observation(check_id="R-03", family="reconciliation", status=PASS,
                            title=f"Proposed minor bridges: {readings[0][2]} in every source", summary="", key="r03")]
    main = counts.most_common(1)[0][0]
    odd = [r for r in readings if r[2] != main]
    agree = [r for r in readings if r[2] == main]

    def parts(s):
        pt = s.get("parts") if isinstance(s, dict) else None
        return (" (" + ", ".join(f"{k} {v}" for k, v in pt.items() if v) + ")") if pt else ""
    summary = (f"{len(agree)} statements give {main}: " + "; ".join(f"{d} {w}{parts(s)}" for d, w, _, s in agree)
               + ". " + "; ".join(f"{d} {w} gives {c}{parts(s)}" for d, w, c, s in odd) + ".")
    if any(isinstance(s, dict) and s.get("parts", {}) and s["parts"].get("widening") not in (None, "-")
           for _, _, _, s in odd):
        summary += (" The DPR table also classes 19 of them as widening, where Schedule B lists them as existing "
                    "bridges reconstructed as new structures — the proposal type differs as well as the total.")
    if outside:
        summary += (" Not counted: " + "; ".join(
            f"'{w['sheet']}' lists {w['n']} minor bridges at chainages {w['chainage'][0]:,.0f}–{w['chainage'][1]:,.0f}, "
            f"outside this project" for w in outside) + " (see TPL-02); the RECAP prices minor bridges from the "
                                                         "in-project sheet.")
    ex = sorted({(s["p"]["doc"], s["count"]) for s in stmts if s["state"] == "existing"})
    if ex:
        summary += " Existing minor bridges (Schedule A vs DPR) are R-04's question, not this one's."
    evid = []
    for d, w, c, s in odd + agree:
        if isinstance(s, dict) and "p" in s:
            evid.append(page_ev(s["p"], s["quote"], f"{c} minor bridges"))
        else:
            evid.append(cell_ev(docs["COST_ESTIMATE"], s["sheet"], f"rows {s['rows'][0]}–{s['rows'][1]}", c,
                                "minor-bridge rows"))
    return [Observation(
        check_id="R-03", family="reconciliation", status=FINDING,
        title=f"Proposed minor bridges: {', '.join(f'{d} {w} says {c}' for d, w, c, _ in odd)}; "
              f"{len(agree)} other statements say {main}",
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="exact", key="r03",
        detail=dict(proposed=[dict(doc=d, where=w, count=c) for d, w, c, _ in readings],
                    existing=[dict(doc=s["p"]["doc"], page=s["p"]["page_no"], count=s["count"])
                              for s in stmts if s["state"] == "existing"],
                    workbook_sheets=[dict(sheet=w["sheet"], n=w["n"], chainage=w["chainage"]) for w in wsheets]),
        evidence=evid)]


# ---- R-04  Existing structures -----------------------------------------------------------------

SCHED_A_TOTALS = {
    "major_bridges": r"No\.\s*of\s+Major\s+Bridges\s+(\d+)",
    "minor_bridges": r"No\.\s*of\s+Minor\s+Bridges\s+(\d+)",
    "box_culverts": r"No\.\s*of\s+Box\s+Culverts\s+(\d+)",
    "pipe_culverts": r"No\.\s*of\s+Pipe\s+Culverts\s+(\d+)",
    "canal_syphons": r"No\.\s*of\s+Canal\s+Syphon\s+(\d+)",
}
DPR_EXISTING = {
    "major_bridges": r"Major Bridges\s*=\s*(\d+)\s*Nos",
    "minor_bridges": r"Minor Bridges?\s*=\s*(\d+)\s*Nos",
    "box_culverts": r"Box Culvert\s*=\s*(\d+)\s*Nos",
    "pipe_culverts_incl_syphons": r"Pipe Culvert\s*=\s*(\d+)\s*Nos",
}


def schedule_a_tables(text: str) -> dict:
    """Row counts of Schedule A §8 (minor bridges) and §9 (culverts, by type)."""
    out = {}
    m = re.search(r"8\.\s*Minor Bridges(.*?)9\.\s*Culverts", text, re.S)
    if m:
        out["minor_bridges"] = len(re.findall(r"^\s*\d+\s+" + nc(CH_ROW) + r"\b", m.group(1), re.M))
    m = re.search(r"9\.\s*Culverts(.*?)10\.\s*Total number of structures", text, re.S)
    if m:
        rows = re.findall(r"^\s*\d+\s+" + nc(CH_ROW) + r"\s+(Pipe|Box|Slab)\s+Culvert\s+\d+\s+[\d.]+\s*(Canal Syphon)?",
                          m.group(1), re.M)
        out["box_culverts"] = sum(1 for t, _ in rows if t == "Box")
        out["pipe_culverts"] = sum(1 for t, s in rows if t == "Pipe" and not s)
        out["canal_syphons"] = sum(1 for _, s in rows if s)
    return out


def r04(con, case_id: str) -> list[Observation]:
    pa = _pages(con, case_id, "SCHEDULE_A")
    full = "\n".join(p["text"] or "" for p in pa)
    totals, tot_ev = {}, {}
    for k, pat in SCHED_A_TOTALS.items():
        for p in pa:
            m = re.search(pat, flat(p["text"]))
            if m:
                totals[k] = int(m.group(1))
                tot_ev[k] = page_ev(p, quote(flat(p["text"]), m.start(), m.end(), 10), f"Schedule A §10 {k}")
                break
    tables = schedule_a_tables(full)
    tbl_pages = {k: next((p for p in pa if re.search(r"8\.\s*Minor Bridges" if k == "minor_bridges" else
                                                     r"9\.\s*Culverts", p["text"] or "")), None) for k in tables}
    other = {}
    for role in ("DPR", "PATSC"):
        for p in _pages(con, case_id, role):
            t = flat(p["text"])
            if not re.search(r"Structures along the Project|Structures along the project stretch", t, re.I):
                continue
            vals = {k: int(m.group(1)) for k, pat in DPR_EXISTING.items() if (m := re.search(pat, t))}
            if vals:
                other[p["doc"]] = (vals, p, t)
                break
    if not totals or not tables:
        return [Observation(check_id="R-04", family="reconciliation", status=UNEVALUABLE,
                            title="Existing structures: Schedule A totals or tables not found", summary="", key="r04")]
    rows = []
    for k in ("major_bridges", "minor_bridges", "box_culverts", "pipe_culverts", "canal_syphons"):
        r = dict(item=k, sched_a_total=totals.get(k), sched_a_table=tables.get(k))
        for doc, (vals, _, _) in other.items():
            r[doc] = vals.get(k) if k != "pipe_culverts" else None
            if k == "pipe_culverts" and "pipe_culverts_incl_syphons" in vals:
                r[doc + " (pipe incl. syphons)"] = vals["pipe_culverts_incl_syphons"]
        rows.append(r)
    diffs = []
    for r in rows:
        vals = {kk: v for kk, v in r.items() if kk != "item" and v is not None and "incl" not in kk}
        if len(set(vals.values())) > 1:
            diffs.append((r["item"], vals))
    # pipe culverts: Schedule A counts syphons apart, the DPR includes them
    pipe_a = (totals.get("pipe_culverts") or 0) + (totals.get("canal_syphons") or 0)
    for doc, (vals, _, _) in other.items():
        if "pipe_culverts_incl_syphons" in vals and vals["pipe_culverts_incl_syphons"] != pipe_a:
            diffs.append(("pipe_culverts_incl_syphons", {"Schedule A §10": pipe_a, doc: vals["pipe_culverts_incl_syphons"]}))
    if not diffs:
        return [Observation(check_id="R-04", family="reconciliation", status=PASS,
                            title="Existing structures agree between Schedule A and the DPR", summary="",
                            key="r04", detail=dict(rows=rows))]
    item, vals = diffs[0]
    name = item.replace("_", " ")
    summary = (f"Existing {name}: Schedule A §10 'Total number of structures' says {totals.get(item)}; Schedule A's own "
               f"§8 table lists {tables.get(item)}"
               + "".join(f"; {doc} says {v[0].get(item)}" for doc, v in other.items() if v[0].get(item) is not None)
               + ". So the odd figure is Schedule A's own total, not the DPR. The other categories agree: "
               + "; ".join(f"{r['item'].replace('_', ' ')} {r['sched_a_total']}" for r in rows
                           if r["item"] != item and r["sched_a_total"] is not None)
               + f" (pipe culverts {totals.get('pipe_culverts')} + {totals.get('canal_syphons')} canal syphons = "
                 f"{pipe_a}, as the DPR counts them). Schedule A is a contract schedule; its total should match "
                 f"its own list.")
    evid = [tot_ev[item]] if item in tot_ev else []
    if tbl_pages.get(item):
        p = tbl_pages[item]
        evid.append(page_ev(p, f"§8 table: {tables[item]} rows", "Schedule A minor-bridge list"))
    for doc, (v, p, t) in other.items():
        m = re.search(DPR_EXISTING[item], t)
        if m:
            evid.append(page_ev(p, quote(t, m.start(), m.end(), 30), f"{doc} existing {name}"))
    return [Observation(
        check_id="R-04", family="reconciliation", status=FINDING,
        title=f"Existing {name}: Schedule A §10 total says {totals.get(item)}, its own §8 list has {tables.get(item)}"
              + "".join(f", {doc} says {v[0].get(item)}" for doc, v in other.items() if v[0].get(item) is not None),
        summary=summary, impact=P.CONTRACTUAL, base_priority=P.MINOR, severity=G.MINOR, method="exact", key="r04",
        detail=dict(rows=rows, differences=[dict(item=i, values=v) for i, v in diffs]),
        evidence=evid)]


# ---- R-07  Survey chainage vs coordinates -------------------------------------------------------

ON_ALIGNMENT_M = 150      # KMZ markers are CAD block points beside the centreline; TMC-1 sits 93 m off
MATCH_M = 100             # a stated chainage this close to the projected one agrees
FLAG_M = 500              # beyond this the stated chainage names a different place


def survey_rows(text: str) -> list[dict]:
    """DPR traffic-survey tables: Table 4-1 rows (name, lat, lon, place, chainage, date) and Table 4-2 ATCC rows."""
    t = flat(text)
    out = []
    for m in re.finditer(r"\b(TMC-\d|TVC-\d|OD)\s+(2\d\.\d{4,})\s+(7\d\.\d{4,})\s+(.{0,40}?)\s*" + CH_ROW +
                         r"\s+(" + nc(DATE_DMY) + ")", t):
        out.append(dict(table="4-1", name=m.group(1), lat=float(m.group(2)), lon=float(m.group(3)),
                        place=m.group(4).strip(), ch=ch(m.group(5), m.group(6)), date=m.group(7),
                        start=m.start(), end=m.end()))
    m0 = re.search(r"Table 4-2", t)
    if m0:
        for m in re.finditer(r"\b(\d)\s+" + CH_ROW + r"\s+(2\d\.\d{4,})\s+(7\d\.\d{4,})", t[m0.end():]):
            out.append(dict(table="4-2", name=f"ATCC-{m.group(1)}", lat=float(m.group(4)), lon=float(m.group(5)),
                            place="", ch=ch(m.group(2), m.group(3)), date=None,
                            start=m0.end() + m.start(), end=m0.end() + m.end()))
    return out


def project_onto(markers: list[tuple[int, float, float]], lat: float, lon: float) -> tuple[float, float]:
    """(design chainage, distance in m) of a point projected onto the marker polyline (local equirectangular)."""
    kx = 111_320 * math.cos(math.radians(lat))
    ky = 110_574
    px, py = lon * kx, lat * ky
    best = (float("inf"), None)
    for (c1, lo1, la1), (c2, lo2, la2) in zip(markers, markers[1:]):
        ax, ay, bx, by = lo1 * kx, la1 * ky, lo2 * kx, la2 * ky
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if not l2:
            continue
        u = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        d = math.hypot(px - (ax + u * dx), py - (ay + u * dy))
        if d < best[0]:
            best = (d, c1 + u * (c2 - c1))
    return best[1], best[0]


def r07(con, case_id: str) -> list[Observation]:
    mk = defaultdict(dict)
    for a in con.execute("SELECT record_id, attribute, value_norm FROM assertions WHERE case_id=? AND"
                         " entity_type='ALIGNMENT_MARKER'", (case_id,)):
        mk[a["record_id"]][a["attribute"]] = float(a["value_norm"])
    markers = sorted((int(v["chainage"]), v["longitude"], v["latitude"]) for v in mk.values()
                     if {"chainage", "longitude", "latitude"} <= v.keys())
    rows, page = [], None
    for p in _pages(con, case_id, "DPR"):
        r = survey_rows(p["text"] or "")
        if len(r) >= 3:
            rows, page = r, p
            break
    if len(markers) < 2 or not rows:
        return [Observation(check_id="R-07", family="reconciliation", status=UNEVALUABLE,
                            title="Survey chainage vs coordinates: KMZ markers or the DPR survey table not found",
                            summary="", key="r07")]
    dm = DatumMap.load(con, case_id)
    for r in rows:
        dch, dist = project_onto(markers, r["lat"], r["lon"])
        r["design"], r["off_m"] = dch, dist
        r["existing"] = dm.convert(int(round(dch)), "DESIGN", "EXISTING")
    judged = [r for r in rows if r["off_m"] <= ON_ALIGNMENT_M]
    # which datum is the table in? count stated chainages that agree with each reading
    agree_ex = sum(1 for r in judged if r["existing"] is not None and abs(r["ch"] - r["existing"]) <= MATCH_M)
    agree_de = sum(1 for r in judged if abs(r["ch"] - r["design"]) <= MATCH_M)
    datum = "EXISTING" if agree_ex >= agree_de else "DESIGN"
    key_of = lambda r: r["existing"] if datum == "EXISTING" else r["design"]      # noqa: E731
    if max(agree_ex, agree_de) < 3:
        return [Observation(check_id="R-07", family="reconciliation", status=UNEVALUABLE,
                            title="Survey chainage vs coordinates: the table's datum cannot be decided",
                            summary=f"{agree_ex} rows agree read as existing, {agree_de} as design.", key="r07")]
    flagged = [r for r in judged if key_of(r) is not None and abs(r["ch"] - key_of(r)) > FLAG_M]
    # the same coordinates printed twice on the page with different chainages
    by_xy = defaultdict(list)
    for r in rows:
        by_xy[(r["lat"], r["lon"])].append(r)
    twins = [v for v in by_xy.values() if len({x["ch"] for x in v}) > 1]
    unc = dm.uncertainty_m("DESIGN", "EXISTING") or 0
    t = flat(page["text"])
    if not flagged and not twins:
        return [Observation(check_id="R-07", family="reconciliation", status=PASS,
                            title=f"Survey chainages agree with their coordinates ({len(judged)} rows on the alignment)",
                            summary="", datum=datum, key="r07")]
    lines, evid = [], []
    for r in flagged:
        tw = next((v for v in twins if r in v), [])
        other = [x for x in tw if x is not r]
        lines.append(
            f"{r['name']} ({r['place'] or 'Table ' + r['table']}): stated {fmt(r['ch'])}, but its coordinates "
            f"({r['lat']}, {r['lon']}) lie {r['off_m']:.0f} m from the alignment at design {fmt(r['design'])} ≈ "
            f"{datum.lower()} {fmt(key_of(r))} (±{unc} m) — {abs(r['ch'] - key_of(r)) / 1000:.2f} km away"
            + (f"; the same page's Table {other[0]['table']} prints the same coordinates as {fmt(other[0]['ch'])}"
               if other else ""))
        evid.append(page_ev(page, quote(t, r["start"], r["end"], 0), f"{r['name']} stated {fmt(r['ch'])}"))
        evid += [page_ev(page, quote(t, x["start"], x["end"], 0), f"same coordinates, {fmt(x['ch'])}") for x in other]
    for v in twins:
        if any(r in flagged for r in v):
            continue
        off = v[0]["off_m"]
        lines.append(f"{' / '.join(x['name'] for x in v)}: the same coordinates ({v[0]['lat']}, {v[0]['lon']}) are "
                     f"printed as " + " and ".join(f"{fmt(x['ch'])} (Table {x['table']})" for x in v)
                     + f"; the point is {off:,.0f} m from the design alignment, so the KMZ cannot say which is right")
        evid += [page_ev(page, quote(t, x["start"], x["end"], 0), f"{x['name']} {fmt(x['ch'])}") for x in v]
    traffic = []
    for p in _pages(con, case_id, "TRAFFIC"):
        tt = flat(p["text"])
        for m in re.finditer(r"LOCATION\s+(\d)\s*[–-]\s*(Near\s+[A-Za-z ]+?)\s*\((?:CH|Ch)\.?\s*" + CH_ROW + r"\)", tt):
            if "...." in tt[m.end():m.end() + 6]:
                continue
            traffic.append(f"{m.group(2)} (CH. {fmt(ch(m.group(3), m.group(4)))})")
            evid.append(page_ev(p, quote(tt, m.start(), m.end(), 0), "Traffic Survey Report count station"))
        if traffic:
            break
    ok = [r for r in judged if r not in flagged]
    summary = ("; ".join(lines) + ". "
               + f"The table is in {datum.lower()} chainage: {max(agree_ex, agree_de)} of the {len(judged)} rows within "
                 f"{ON_ALIGNMENT_M} m of the alignment agree with their coordinates to {MATCH_M} m ("
               + ", ".join(f"{r['name']} {abs(r['ch'] - key_of(r)):.0f} m" for r in ok if abs(r['ch'] - key_of(r)) <= MATCH_M)
               + "). "
               + (f"The Traffic Survey Report names its count stations {', '.join(traffic)}. " if traffic else "")
               + f"The DPR's text repeats the stated chainages ('Ch. 141+750 and Ch. 164+000')."
               if "141+750 and Ch. 164+000" in t else "; ".join(lines) + ".")
    head = ", ".join("{} stated {}, coordinates give ~{}".format(r["name"], fmt(r["ch"]), fmt(key_of(r)))
                     for r in flagged)
    n_twin = sum(1 for v in twins if not any(r in flagged for r in v))
    return [Observation(
        check_id="R-07", family="reconciliation", status=FINDING,
        title=f"Survey chainage vs coordinates: {head}"
              + (f"; {n_twin} more point printed with two chainages" if n_twin else ""),
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="tolerance",
        datum=datum, cites_chainage=True, key="r07",
        detail=dict(table_datum=datum, on_alignment_m=ON_ALIGNMENT_M, match_m=MATCH_M, flag_m=FLAG_M,
                    rows=[dict(name=r["name"], table=r["table"], stated=fmt(r["ch"]), lat=r["lat"], lon=r["lon"],
                               off_alignment_m=round(r["off_m"]), design=fmt(r["design"]),
                               existing=fmt(r["existing"]) if r["existing"] is not None else None,
                               difference_m=round(r["ch"] - key_of(r)) if key_of(r) is not None else None)
                          for r in rows]),
        evidence=evid)]


# ---- R-09  LVUP chainage and skew ---------------------------------------------------------------

def schedule_b_lvups(text: str) -> list[dict]:
    m = re.search(r"Light Vehicle Underpasses \(LVUP\)(.*?)(?:2\.9\.4|Small Vehicle Underpasses)", text, re.S)
    if not m:
        return []
    out = []
    for r in re.finditer(r"^\s*(\d+)\s+" + CH_ROW + r"\s+([\d.]+)\s+(Yes|No)\s+(\d+\s*x\s*\d+)\s+([\d.]+)\s+(\S+)",
                         m.group(1), re.M):
        sk = r.group(8)
        out.append(dict(sr=int(r.group(1)), ch=ch(r.group(2), r.group(3)), span=r.group(6).replace(" ", ""),
                        skew=None if sk in ("-", "–") else re.sub(r"[o°º]$", "", sk)))
    return out


def dpr_lvups(text: str) -> list[dict]:
    out = []
    for m in re.finditer(r"Table 6-11 Proposed LVUP Locations(.*?)Table 6-12", text, re.S):
        if m.group(1).lstrip().startswith("."):          # the list of tables, not the table
            continue
        for r in re.finditer(r"^\s*(\d+)\.\s+" + CH_ROW + r"\s+(\d+\s*x\s*\d+)\s+(\S+)\s+", m.group(1), re.M):
            sk = r.group(5)
            out.append(dict(sr=int(r.group(1)), ch=ch(r.group(2), r.group(3)), span=r.group(4).replace(" ", ""),
                            skew=None if sk in ("-", "–") else re.sub(r"[o°º]$", "", sk)))
        if out:
            break
    return out


def r09(con, case_id: str) -> list[Observation]:
    pb = _pages(con, case_id, "SCHEDULE_B")
    pd = _pages(con, case_id, "DPR")
    b_page = next((p for p in pb if "Light Vehicle Underpasses (LVUP)" in (p["text"] or "")), None)
    sb = schedule_b_lvups(b_page["text"]) if b_page else []
    d_text = "\n".join(p["text"] or "" for p in pd)
    dd = dpr_lvups(d_text)
    d_pages = sorted({p["page_no"] for p in pd if "Table 6-11" in (p["text"] or "") and "...." not in (p["text"] or "")})
    if not sb or not dd:
        return [Observation(check_id="R-09", family="reconciliation", status=UNEVALUABLE,
                            title="LVUP chainage and skew: a table was not found", summary="", key="r09")]
    drawn = defaultdict(set)
    for p in _pages(con, case_id, "PLAN_PROFILE"):
        for m in re.finditer(r"TYPE:\s*LVUP\s+CHAINAGE:\s*" + CH, p["text"] or ""):
            drawn[ch(m.group(1), m.group(2))].add(p["page_no"])
    by_sr = {r["sr"]: r for r in dd}
    diffs = []
    for b in sb:
        d = by_sr.get(b["sr"])
        if not d or abs(d["ch"] - b["ch"]) > 50:
            d = min(dd, key=lambda x: abs(x["ch"] - b["ch"]))
            if abs(d["ch"] - b["ch"]) > 50:
                diffs.append(dict(sr=b["sr"], schedule_b=fmt(b["ch"]), dpr=None, what="missing in DPR"))
                continue
        what = []
        if d["ch"] != b["ch"]:
            what.append("chainage")
        if (b["skew"] or None) != (d["skew"] or None):
            what.append("skew")
        if what:
            near = sorted(c for c in drawn if abs(c - b["ch"]) <= 50)
            diffs.append(dict(sr=b["sr"], schedule_b=fmt(b["ch"]), dpr=fmt(d["ch"]), skew_b=b["skew"], skew_d=d["skew"],
                              what="+".join(what), drawings=[fmt(c) for c in near],
                              drawing_pages=sorted(set().union(*(drawn[c] for c in near))) if near else []))
    if not diffs:
        return [Observation(check_id="R-09", family="reconciliation", status=PASS,
                            title=f"LVUPs: Schedule B and DPR Table 6-11 agree on all {len(sb)}", summary="",
                            datum="DESIGN", key="r09")]
    t = flat(b_page["text"])

    def line(x):
        s = f"LVUP {x['sr']}: Schedule B {x['schedule_b']}"
        if "chainage" in x["what"]:
            s += f" vs DPR {x['dpr']}" + (f" (the Plan & Profile draws it at {', '.join(x['drawings'])})" if x["drawings"] else "")
        if "skew" in x["what"]:
            s += f"; skew {x['skew_b'] + '°' if x['skew_b'] else '–'} in Schedule B vs {x['skew_d'] + '°' if x['skew_d'] else '–'} in the DPR"
        return s
    n_ch = sum(1 for x in diffs if "chainage" in x["what"])
    n_sk = sum(1 for x in diffs if "skew" in x["what"])
    evid = [page_ev(b_page, quote(t, *next((m.start(), m.end()) for m in re.finditer(re.escape(x["schedule_b"]), t)), 30),
                    f"Schedule B LVUP {x['sr']}") for x in diffs if x["schedule_b"] in t]
    dt = flat(d_text)
    for x in diffs:
        if x["dpr"] and x["dpr"] in dt:
            i = dt.find(x["dpr"])
            p = next((p for p in pd if x["dpr"] in (p["text"] or "") and p["page_no"] in d_pages), None)
            if p:
                evid.append(page_ev(p, quote(dt, i, i + len(x["dpr"]), 30), f"DPR Table 6-11 LVUP {x['sr']}"))
    return [Observation(
        check_id="R-09", family="reconciliation", status=FINDING,
        title=f"LVUPs: Schedule B §2.9.3 vs DPR Table 6-11 — {n_ch} chainage{'s' if n_ch != 1 else ''} and "
              f"{n_sk} skew differ (" + "; ".join(
                  (f"{x['schedule_b']}/{x['dpr']}" if "chainage" in x["what"] else "")
                  + (f"{' ' if 'chainage' in x['what'] else ''}skew {x['skew_b'] or '–'}°/{x['skew_d'] or '–'} at {x['schedule_b']}"
                     if "skew" in x["what"] else "") for x in diffs) + ")",
        summary="; ".join(line(x) for x in diffs) + f". The other {len(sb) - len(diffs)} of {len(sb)} LVUPs agree. "
                "Schedule B is the contract schedule; the DPR and drawings should match it or it should be corrected.",
        impact=P.CONTRACTUAL, base_priority=P.MINOR, severity=G.MINOR, method="exact", datum="DESIGN",
        cites_chainage=True, key="r09", detail=dict(differences=diffs, schedule_b=len(sb), dpr=len(dd)),
        evidence=evid)]


# ---- R-10  One structure, two chainages inside one document --------------------------------------

def major_bridge_mentions(text: str) -> list[tuple[int, str, int, int]]:
    """(chainage, skew or '', start, end) for every major-bridge row in Schedule B: the footpath table
    ('4 Major Bridge 147+960 45°') and the new-bridge table ('4 147+970 3 x 35.35 106.06 Stream … 45°')."""
    out = []
    for m in re.finditer(r"\bMajor Bridge\s+" + CH_ROW + r"\s+(\d+)\s*°", text):
        out.append((ch(m.group(1), m.group(2)), m.group(3), m.start(), m.end()))
    for m in re.finditer(r"^\s*\d+\s+" + CH_ROW + r"\s+\d+\s*x\s*[\d.]+\s+[\d.]+\s+(?:Stream|Viaduct|River|Canal|Nalla)"
                         r"\s+2\s*x\s*[\d.]+\s+\S+\s+(\S+)", text, re.M):
        sk = re.sub(r"[°o]$", "", m.group(3))
        out.append((ch(m.group(1), m.group(2)), "" if sk in ("-", "–") else sk, m.start(), m.end()))
    return out


def r10(con, case_id: str) -> list[Observation]:
    out = []
    for role in ("SCHEDULE_B",):
        pages = _pages(con, case_id, role)
        ments = []
        for p in pages:
            for c, sk, s, e in major_bridge_mentions(p["text"] or ""):
                ments.append(dict(ch=c, skew=sk, p=p, quote=quote(p["text"], s, e, 10)))
        if not ments:
            out.append(Observation(check_id="R-10", family="reconciliation", status=UNEVALUABLE,
                                   title="Major bridges: no rows found in Schedule B", summary="", key="r10"))
            continue
        pairs = []
        for i, a in enumerate(ments):
            for b in ments[i + 1:]:
                if 0 < abs(a["ch"] - b["ch"]) <= 50 and (not a["skew"] or not b["skew"] or a["skew"] == b["skew"]):
                    pairs.append((a, b))
        if not pairs:
            out.append(Observation(check_id="R-10", family="reconciliation", status=PASS,
                                   title=f"Major bridges: each has one chainage in {pages[0]['doc']}", summary="",
                                   datum="DESIGN", key="r10"))
            continue
        elsewhere = defaultdict(list)
        for other, ctx in (("PATSC", r"(?:Major Bridge|MJB|Stream).{{0,80}}{c}|{c}.{{0,80}}(?:Stream|MJB)"),
                           ("PLAN_PROFILE", r"TYPE:\s*MJB\s*CHAINAGE:\s*{c}|{c}[\s-]+MJB\b"),
                           ("DPR", r"Major Bridge.{{0,80}}{c}")):
            for p in _pages(con, case_id, other):
                t = flat(p["text"])
                for a, b in pairs:
                    for c in (a["ch"], b["ch"]):
                        cs = rf"\b{c // 1000}\+{c % 1000:03d}\b"
                        if re.search(ctx.format(c=cs), t):
                            elsewhere[c].append(f"{p['doc']} p{p['page_no']}")
        a, b = pairs[0]
        sk = a["skew"] or b["skew"]
        summary = (" ".join(f"{pages[0]['doc']} p{x['p']['page_no']}: “{x['quote']}”." for x in (a, b))
                   + f" Same skew ({sk}°), {abs(a['ch'] - b['ch'])} m apart: one bridge, two chainages in one contract "
                     f"schedule. "
                   + " ".join(f"{fmt(c)} also appears in {', '.join(sorted(set(v))[:4])}." for c, v in sorted(elsewhere.items())))
        out.append(Observation(
            check_id="R-10", family="reconciliation", status=FINDING,
            title=f"Major bridge given two chainages inside {pages[0]['doc']}: "
                  + "; ".join(f"{fmt(x['ch'])} (p{x['p']['page_no']}) vs {fmt(y['ch'])} (p{y['p']['page_no']})"
                              for x, y in pairs),
            summary=summary, impact=P.CONTRACTUAL, base_priority=P.MINOR, severity=G.MINOR, method="exact",
            datum="DESIGN", cites_chainage=True, key="r10",
            detail=dict(pairs=[dict(a=fmt(x["ch"]), a_page=x["p"]["page_no"], b=fmt(y["ch"]), b_page=y["p"]["page_no"],
                                    skew=x["skew"] or y["skew"]) for x, y in pairs],
                        elsewhere={fmt(c): sorted(set(v)) for c, v in elsewhere.items()}),
            evidence=[page_ev(x["p"], x["quote"], f"major bridge {fmt(x['ch'])}") for x in (a, b)]))
    return out


# ---- R-11  Curve TCS assignment: REF1 vs the issued TCS Schedule -------------------------------

def _hdr(vals: list, name: str, start: int = 0) -> int | None:
    for j in range(start, len(vals)):
        v = vals[j]
        if isinstance(v, str) and v.strip().lower() == name.lower():
            return j
    return None


def ref1_curves(rows: list[tuple]) -> tuple[list[dict], list[dict], dict]:
    """(curves, REF1 TCS lookup rows, REF1 code → paved width) from the REF1 sheet."""
    h = rows[0][1]
    c_type, c_b, c_c = _hdr(h, "Type"), _hdr(h, "Start Station"), _hdr(h, "End Station")
    c_r, c_v = _hdr(h, "Radius"), _hdr(h, "Speed")
    c_sr, c_no, c_e, c_tcs = _hdr(h, "Sr. No."), _hdr(h, "Curve Number"), _hdr(h, "Formula e%"), _hdr(h, "TCS")
    c_ls, c_le = _hdr(h, "Start"), _hdr(h, "End")
    c_lt = _hdr(h, "TCS", (c_tcs or 0) + 1)
    c_pw = _hdr(h, "Paved Width")
    c_wt = _hdr(h, "TCS", (c_lt or 0) + 1)
    c_ww = _hdr(h, "Paved Width", (c_pw or 0) + 1)
    curves, lookup, width = [], [], {}
    for r, v in rows[1:]:
        g = lambda j: v[j] if j is not None and j < len(v) else None      # noqa: E731
        if isinstance(g(c_sr), (int, float)):
            curves.append(dict(row=r, sr=int(g(c_sr)), name=g(c_no), b=float(g(c_b)), c=float(g(c_c)),
                               radius=g(c_r), speed=g(c_v), e=g(c_e), tcs=g(c_tcs)))
        if isinstance(g(c_ls), (int, float)) and isinstance(g(c_le), (int, float)):
            lookup.append(dict(row=r, f=g(c_ls), t=g(c_le), code=norm_tcs(g(c_lt)), width=g(c_pw)))
        if isinstance(g(c_wt), str) and g(c_ww) is not None:
            width[norm_tcs(g(c_wt))] = g(c_ww)
    return curves, lookup, width


def classify_curves(curves: list[dict], issued: list[tuple[int, int, str]]) -> dict:
    """Compare each curve's REF1 TCS with the issued codes over the curve's extent.
    agree      one issued segment holds the whole curve and its code is REF1's
    differ     REF1's code is not given anywhere on the curve by the issued schedule
    partial    the curve straddles issued segments and REF1's code is one of them
    na         REF1's lookup failed (#N/A)"""
    res = dict(agree=[], differ=[], partial=[], na=[], midpoint_differ=[])
    for cv in curves:
        t = cv["tcs"]
        if not isinstance(t, str) or t.startswith("#") or not norm_tcs(t):
            res["na"].append(cv)
            continue
        code = norm_tcs(t)
        over = sorted({c for f, to, c in issued if f < cv["c"] and to > cv["b"]})
        mid = (cv["b"] + cv["c"]) / 2
        at_mid = next((c for f, to, c in issued if f <= mid < to), None)
        cv = dict(cv, issued=over, issued_mid=at_mid, code=code)
        if at_mid != code:
            res["midpoint_differ"].append(cv)
        if code not in over:
            res["differ"].append(cv)
        elif len(over) > 1:
            res["partial"].append(cv)
        else:
            res["agree"].append(cv)
    return res


def r11(con, case_id: str) -> list[Observation]:
    from app.validate.intervals import sources
    docs = _docs(con, case_id)
    wb = workbook(docs.get("CURVE_REPORT"))
    iss = next((s for s in sources(con, case_id) if s.table.doc_id == docs.get("TCS_SCHEDULE", {}).get("doc_id")), None)
    if not wb or "REF1" not in wb or not iss:
        return [Observation(check_id="R-11", family="reconciliation", status=UNEVALUABLE,
                            title="Curve TCS assignment: REF1 or the issued TCS Schedule not found", summary="", key="r11")]
    curves, lookup, width = ref1_curves(wb["REF1"])
    issued = [(s.f, s.t, norm_tcs(s.code) or s.code) for s in iss.segs if s.code]
    if not issued:
        return [Observation(check_id="R-11", family="reconciliation", status=UNEVALUABLE, key="r11",
                            title="Curve TCS assignment not checked: no TCS code was read from the issued TCS Schedule",
                            summary=f"{len(iss.segs)} interval(s) read, none with a TCS code.")]
    res = classify_curves(curves, issued)
    n, na = len(curves), len(res["na"])
    resolved = n - na
    na_e = [c for c in res["na"] if c["e"] not in (None, "")]
    suffix_only = [c for c in res["differ"] if any(re.sub(r"[A-Z]$", "", x) == c["code"] for x in c["issued"])]
    l_bounds = {x["f"] for x in lookup} | {x["t"] for x in lookup}
    i_bounds = {f for f, _, _ in issued} | {t for _, t, _ in issued}
    identical = len({(x["f"], x["t"]) for x in lookup} & {(f, t) for f, t, _ in issued})
    ref_codes = sorted({x["code"] for x in lookup if x["code"]}, key=lambda s: (len(s), s))
    missing_w = sorted({c for _, _, c in issued if c and c.startswith("TCS") and c not in width}, key=lambda s: (len(s), s))
    if not res["differ"] and not na:
        return [Observation(check_id="R-11", family="reconciliation", status=PASS,
                            title=f"REF1 assigns every one of {n} curves the issued TCS", summary="", key="r11")]
    d = docs["CURVE_REPORT"]
    ex = res["differ"][:12]
    examples = "; ".join(f"curve {c['sr']} ({c['name']}, {fmt(c['b'])}–{fmt(c['c'])}, R {c['radius']}, "
                         f"{c['speed']} km/h): REF1 {c['code']}, issued {'/'.join(c['issued'])}" for c in ex[:6])
    summary = (f"REF1 (the Curve Report sheet that feeds the e% selection) finds a TCS for each curve with its own "
               f"{len(lookup)}-row TCS table and an exact-containment lookup. Of {n} curves, {resolved} get a code and "
               f"{na} get #N/A (the curve straddles a boundary of REF1's table); {len(na_e)} of those {na} still carry a "
               f"value in 'Formula e%'. Compared with the issued TCS Schedule over each curve's extent: "
               f"{len(res['agree'])} agree, {len(res['differ'])} carry a code the issued schedule does not give "
               f"anywhere on the curve, and {len(res['partial'])} straddle an issued boundary and match only part of it. "
               f"By the curve's midpoint {len(res['midpoint_differ'])} of {resolved} differ. "
               f"{len(suffix_only)} of the {len(res['differ'])} differ only by suffix (REF1 has no suffixed codes: "
               f"{', '.join(sorted({c['code'] + '→' + '/'.join(c['issued']) for c in suffix_only}))}). Examples: {examples}. "
               f"REF1's table uses {len(ref_codes)} codes ({', '.join(ref_codes)}), the issued schedule 19; they share "
               f"{identical} identical intervals and {len(l_bounds & i_bounds)} of {len(l_bounds)} boundary points. "
               f"REF1's paved-width table has no entry for {', '.join(missing_w)}, so the width that drives e% "
               f"cannot be the issued cross-section's for those segments.")
    evid = [cell_ev(d, "REF1", f"L{c['row']}", c["code"], f"curve {c['sr']}: issued {'/'.join(c['issued'])}") for c in ex]
    evid += [cell_ev(d, "REF1", f"L{c['row']}", c["tcs"], f"curve {c['sr']}: lookup failed") for c in res["na"][:4]]
    return [Observation(
        check_id="R-11", family="reconciliation", status=FINDING,
        title=f"Curve TCS in REF1 vs the issued TCS Schedule: {len(res['differ'])} of {resolved} curves carry a code "
              f"the schedule does not give on that curve, {len(res['partial'])} more match only in part "
              f"({len(res['midpoint_differ'])} by midpoint); {na} of {n} get #N/A, {len(na_e)} of them still with an e%",
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MAJOR, severity=G.MAJOR, method="exact",
        datum="DESIGN", cites_chainage=True, key="r11",
        detail=dict(curves=n, resolved=resolved, na=na, na_with_e=len(na_e), agree=len(res["agree"]),
                    differ=len(res["differ"]), partial=len(res["partial"]), midpoint_differ=len(res["midpoint_differ"]),
                    suffix_only=len(suffix_only), ref1_rows=len(lookup), issued_rows=len(issued),
                    identical_intervals=identical, ref1_codes=ref_codes, width_missing_for=missing_w,
                    differing=[dict(sr=c["sr"], name=c["name"], start=fmt(c["b"]), end=fmt(c["c"]), radius=c["radius"],
                                    speed=c["speed"], ref1=c["code"], issued=c["issued"]) for c in res["differ"]],
                    partial_curves=[dict(sr=c["sr"], ref1=c["code"], issued=c["issued"]) for c in res["partial"]],
                    na_curves=[dict(sr=c["sr"], name=c["name"], start=fmt(c["b"]), e=c["e"]) for c in res["na"]]),
        evidence=evid)]


# ---- R-14  One TCS segment, two start chainages inside Schedule B --------------------------------

HEADING = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,3})\s+(?:\([a-z]\)\s*)?[A-Z][a-z]{2,}", re.M)
ROW_END = re.compile(r"\n\s*(?:\d+\s+)?" + nc(CH_TEXT) + r"|\.\s|\n\s*\n")


def sectioned_pages(pages: list[dict]) -> list[tuple[dict, list[tuple[int, str]]]]:
    """Each page with its heading positions; the section open at the top of a page carries over."""
    out, current = [], None
    for p in pages:
        t = p["text"] or ""
        heads = [(0, current)] if current else []
        for m in HEADING.finditer(t):
            heads.append((m.start(), m.group(1)))
        if heads:
            current = heads[-1][1]
        out.append((p, heads))
    return out


def section_at(heads: list[tuple[int, str]], pos: int) -> str | None:
    sec = None
    for s, h in heads:
        if s <= pos:
            sec = h
    return sec


def segment_start_statements(sp: list, seg_f: int, seg_t: int, code: str) -> list[dict]:
    """Every range in the sectioned pages that ends where the segment ends, starts within 5 km before it,
    and names the segment's code (suffix ignored) on the same table row or in the same sentence."""
    base = lambda c: re.sub(r"[A-Z]$", "", c or "")      # noqa: E731
    a, b = divmod(seg_t, 1000)
    pat = re.compile(r"\b" + CH + rf"\s*(?:to\s*|–\s*|-\s*)?{a}\s*\+\s*{b:03d}\b")
    hits = []
    for p, heads in sp:
        t = p["text"] or ""
        for m in pat.finditer(t):
            start = ch(m.group(1), m.group(2))
            if not 0 < seg_t - start <= 5_000:
                continue
            # the code must sit on the same table row, or in the same sentence of prose
            stop = ROW_END.search(t, m.end())
            window = t[m.end(): min(stop.start() if stop else len(t), m.end() + 250)]
            # a list of codes ('TCS - 01, 02, 05') names the stretches a rule applies to, not the segment
            codes = {norm_tcs("TCS-" + x) for x in re.findall(r"TCS\s*-\s*(\d+[A-Z]?)(?!\s*,)", window)}
            if not any(base(c) == base(code) for c in codes if c):
                continue
            ln = re.match(r"\s*(?:-\s+)?(\d{3,5})\b", t[m.end(): m.end() + 40])
            hits.append(dict(start=start, p=p, section=section_at(heads, m.start()),
                             length=int(ln.group(1)) if ln else None, quote=quote(t, m.start(), m.end(), 40)))
    return hits


def r14(con, case_id: str) -> list[Observation]:
    docs = _docs(con, case_id)
    from app.validate.intervals import sources
    iss = next((s for s in sources(con, case_id) if s.table.doc_id == docs.get("TCS_SCHEDULE", {}).get("doc_id")), None)
    pb = _pages(con, case_id, "SCHEDULE_B")
    if not iss or not pb:
        return [Observation(check_id="R-14", family="reconciliation", status=UNEVALUABLE,
                            title="TCS segment starts in Schedule B: issued schedule or Schedule B not found",
                            summary="", key="r14")]
    out = []
    sp = sectioned_pages(pb)
    for seg in iss.segs:
        code = norm_tcs(seg.code) or ""
        if not code.startswith("TCS"):
            continue
        hits = segment_start_statements(sp, seg.f, seg.t, code)
        starts = sorted({h["start"] for h in hits})
        if len(starts) < 2:
            continue
        groups = {s: [h for h in hits if h["start"] == s] for s in starts}
        odd = [s for s in starts if s != seg.f]

        def where(s):
            return "; ".join(f"§{h['section'] or '?'} p{h['p']['page_no']}" for h in groups[s])
        len_note = []
        for s in odd:
            for h in groups[s]:
                if h["length"] and h["length"] == seg.t - seg.f and h["length"] != seg.t - s:
                    len_note.append(f"the §{h['section']} row starting {fmt(s)} prints a length of {h['length']:,} m, "
                                    f"which is {fmt(seg.f)}–{fmt(seg.t)}, not {fmt(s)}–{fmt(seg.t)} ({seg.t - s:,} m)")
        summary = (f"The issued TCS Schedule and Schedule B §2.10 give {code} as {fmt(seg.f)}–{fmt(seg.t)} "
                   f"({seg.t - seg.f:,} m). Schedule B itself starts it at "
                   + "; ".join(f"{fmt(s)} in {where(s)}" for s in starts) + ". "
                   + (" ".join(len_note).capitalize() + ". " if len_note else "")
                   + f"The {abs(seg.f - odd[0]):,} m between the two starts carries a different cross-section, "
                     f"pavement type and slip-road length depending on which section is read. This is the same TCS "
                     f"chain as R-01 and R-13.")
        out.append(Observation(
            check_id="R-14", family="reconciliation", status=FINDING,
            title=f"Schedule B contradicts itself on where {code} starts: "
                  + " vs ".join(f"{fmt(s)} ({where(s)})" for s in starts),
            summary=summary, impact=P.CONTRACTUAL, base_priority=P.MAJOR, severity=G.MAJOR, method="exact",
            datum="DESIGN", cites_chainage=True, key=f"r14:{code}",
            detail=dict(code=code, issued=[fmt(seg.f), fmt(seg.t)],
                        statements=[dict(start=fmt(h["start"]), section=h["section"], page=h["p"]["page_no"],
                                         length=h["length"], quote=h["quote"]) for h in hits]),
            evidence=[page_ev(h["p"], h["quote"], f"{code} from {fmt(h['start'])} (§{h['section']})") for h in hits]))
    if not out:
        out.append(Observation(check_id="R-14", family="reconciliation", status=PASS,
                               title="Schedule B gives each TCS segment one start chainage", summary="",
                               datum="DESIGN", key="r14"))
    return out


def run(con, case_id: str) -> list[Observation]:
    out = []
    for fn in (r02, r03, r04, r05, r07, r08, r09, r10, r11, r14):
        out += fn(con, case_id)
    return out
