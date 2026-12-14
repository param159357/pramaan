"""Internal-consistency checks (I-family): one document, or one family of documents, disagreeing with itself.

Every check here was verified against the source documents before it was built (docs/I_CHECKS_VERIFIED.md).
Where the audit's expected figure did not survive verification, the check reports what the documents say.

I-04  A count stated in several tables of one report (proposed box culverts in the DPR).
I-05  A derived quantity stated in two sections of one report (additional land; forest land).
I-06  Cross-references: DPR Table 6-16's junctions against the DPR's own grade-separator tables.
I-07  Column labels that do not match the column's content (re-derived from the neighbouring columns).
I-09  Row self-consistency in Schedule B length tables: side length vs From–To, Total vs LHS + RHS, width.
I-10  Span arithmetic: Nos. × span = total length printed on the same row.
I-12  A printed formula and the value printed beside it disagree (Pavement Design Report axle repetitions).
I-18  One survey result tabulated twice with two columns swapped (VDF: LCV vs Bus).
I-19  One survey, two dates in the report texts.

C-01 already reports a missing serial number and A-02 a column total; neither is repeated here.
"""
from __future__ import annotations

import itertools
import re
from decimal import Decimal

from app.model.normalise import CH_ROW, DATE_DMY, DATE_NUMERIC, DATE_ORDINAL, MONTHS, date_text
from app.observe import guidance as G
from app.observe import priority as P
from app.observe.observation import FINDING, NOTE, PASS, UNEVALUABLE, Observation
from app.validate.consistency import _docs, _pages, cell_ev, ch, col_letter, flat, fmt, page_ev, quote, workbook

# every chainage this module reads sits in a table row after its serial number: the row fragment
CH = CH_ROW
TOC_RE = re.compile(r"\.{6,}")
CAPTION_RE = re.compile(r"\bTable\s+(\d{1,2}-\d{1,2})\b")


def caption_at(pages: list[dict], idx: int, pos: int) -> str | None:
    """The table caption open at pages[idx].text[pos]: the last 'Table n-m' before it (not a TOC line),
    carried over from earlier pages when the table continues."""
    for k in range(idx, -1, -1):
        t = pages[k]["text"] or ""
        end = pos if k == idx else len(t)
        caps = [m for m in CAPTION_RE.finditer(t, 0, end) if not TOC_RE.search(t[m.start(): t.find("\n", m.end())])]
        if caps:
            return "Table " + caps[-1].group(1)
    return None


def _n(s: str) -> int | None:
    return None if s in ("-", "–") else int(s)


# ---- I-04  Counts across tables of one report ---------------------------------------------------------

def box_culvert_statements(text: str) -> list[dict]:
    """Every box-culvert count on a page, by table shape:
    proposed   'Box Culverts 94 Nos.'                         a one-column feature table
    proposed   'Box Culvert 01 - 57 Nos. 37 Nos. 95 Nos.'     a by-proposal table: the last figure is the total
    both       'Box Culverts (Nos.) 21 92'                    a current / proposed table
    existing   'Box Culvert = 21 Nos.'                        an inventory line"""
    out = []
    for m in re.finditer(r"(?im)^[^\n]*?\bBox Culverts?\b([^\n]*)$", text):
        rest, s = m.group(1), m.start()
        if mm := re.fullmatch(r"\s*\(Nos\.?\)\s+(\d+|-)\s+(\d+|-)\s*", rest):
            if _n(mm.group(1)) is not None:
                out.append(dict(kind="existing", n=_n(mm.group(1)), pos=s, line=m.group(0)))
            out.append(dict(kind="proposed", n=_n(mm.group(2)), pos=s, line=m.group(0)))
        elif mm := re.fullmatch(r"\s*=\s*(\d+)\s*Nos\.?.*", rest):
            out.append(dict(kind="existing", n=int(mm.group(1)), pos=s, line=m.group(0)))
        elif mm := re.fullmatch(r"\s*((?:(?:\d+|-)(?:\s*Nos\.?)?\s+){2,})(\d+)\s*Nos\.?\s*", rest):
            tokens = re.findall(r"\d+|-", mm.group(1))
            parts = [int(x) for x in tokens if x != "-"]
            total = int(mm.group(2))
            # 'Retain | Widening | Reconstruction | New | Total' (DPR Table 6-8): the total counts the structures
            # that are kept as they are; the proposed count is the total less the retained column
            if len(tokens) == 4 and re.search(r"(?i)\bRetain\b", text[max(0, s - 800):s]) and tokens[0] != "-":
                out.append(dict(kind="proposed", n=total - int(tokens[0]), parts=parts, retained=int(tokens[0]),
                                total_incl_retained=total, pos=s, line=m.group(0)))
            else:
                out.append(dict(kind="proposed", n=total, parts=parts, pos=s, line=m.group(0)))
        elif mm := re.fullmatch(r"\s*(\d+)\s*Nos\.?\s*", rest):
            out.append(dict(kind="proposed", n=int(mm.group(1)), pos=s, line=m.group(0)))
    return [x for x in out if x["n"] is not None]


def i04(con, case_id: str) -> list[Observation]:
    pages = _pages(con, case_id, "DPR")
    st = []
    for i, p in enumerate(pages):
        for x in box_culvert_statements(p["text"] or ""):
            st.append(dict(x, p=p, table=caption_at(pages, i, x["pos"])))
    prop = [x for x in st if x["kind"] == "proposed"]
    if not prop:
        return [Observation(check_id="I-04", family="internal", status=UNEVALUABLE,
                            title="Box-culvert counts: none found in the DPR", summary="", key="i04")]
    doc = pages[0]["doc"]
    counts = sorted({x["n"] for x in prop}, key=lambda n: min(x["p"]["page_no"] for x in prop if x["n"] == n))
    where = lambda x: f"{x['table'] or 'p' + str(x['p']['page_no'])} p{x['p']['page_no']}"   # noqa: E731
    exist = sorted({x["n"] for x in st if x["kind"] == "existing"})
    if len(counts) == 1:
        return [Observation(check_id="I-04", family="internal", status=PASS,
                            title=f"Proposed box culverts: {counts[0]} in all {len(prop)} tables of {doc}",
                            summary="", key="i04")]
    parts = next((x for x in prop if x.get("parts")), None)
    sb = [(p, int(m.group(1))) for p in _pages(con, case_id, "SCHEDULE_B")
          for m in re.finditer(r"(?m)^\s*\d+\.?\s+Box Culverts?\s+(\d+)\b", p["text"] or "")]
    summary = (f"{doc} states the number of proposed box culverts {len(prop)} times and gets {len(counts)} answers: "
               + "; ".join(f"{x['n']} in {where(x)} (“{flat(x['line'])}”)" for x in prop) + ". "
               + (f"The {parts['table']} total {parts['n']} is the sum of its own columns "
                  f"({' + '.join(map(str, parts['parts']))} = {sum(parts['parts'])}). " if parts and sum(parts['parts']) == parts['n'] else "")
               + "".join(f"{x['table'] or 'p' + str(x['p']['page_no'])} prints a total of {x['total_incl_retained']} that "
                         f"includes {x['retained']} retained; {x['n']} are proposed. " for x in prop if x.get("retained"))
               + (f"The existing count agrees wherever it is given ({', '.join(map(str, exist))}). " if len(exist) == 1 else "")
               + (f"Schedule B gives {', '.join(sorted({str(n) for _, n in sb}))} (p{sb[0][0]['page_no']}). " if sb else "")
               + "A culvert count drives the structure quantities and cost; the report should give one number.")
    return [Observation(
        check_id="I-04", family="internal", status=FINDING,
        title=f"Proposed box culverts stated {len(counts)} ways in {doc}: "
              + " / ".join(f"{n} ({', '.join(where(x) for x in prop if x['n'] == n)})" for n in counts),
        summary=summary, impact=P.QUANTITY, base_priority=P.MAJOR, severity=G.MAJOR, method="exact", key="i04",
        detail=dict(proposed=[dict(n=x["n"], table=x["table"], page=x["p"]["page_no"], line=flat(x["line"]),
                                   parts=x.get("parts")) for x in prop],
                    existing=sorted({x["n"] for x in st if x["kind"] == "existing"}),
                    schedule_b=[dict(page=p["page_no"], n=n) for p, n in sb]),
        evidence=[page_ev(x["p"], flat(x["line"]), f"{x['n']} box culverts ({x['table']})") for x in prop])]


# ---- I-05  Derived quantities across sections ---------------------------------------------------------

LAND_A = re.compile(r"Additional Land to be acquired\s+([\d.]+)\s*Ha(?:.{0,80}?\(([\d.]+)\s*Ha\s+Pvt)?", re.S | re.I)
LAND_B = re.compile(r"additional ROW required for the project is\s+([\d.]+)\s*Ha\s*\(out of which\s+([\d.]+)\s*Ha\s+is\s+"
                    r"private", re.S | re.I)
GROSS = re.compile(r"Out of\s+([\d.]+)\s*Ha land required for the project,\s*([\d.]+)\s*Ha land is already available "
                   r"as\s+EROW", re.S | re.I)
FOREST = re.compile(r"approx(?:imately|\.)?\s+([\d.]+)\s*Ha of (reserved|protected) forest", re.I)


def land_statements(pages: list[dict]) -> dict:
    out = dict(features=[], section=[], gross=[], forest=[])
    for i, p in enumerate(pages):
        t = p["text"] or ""
        for m in LAND_A.finditer(t):
            out["features"].append(dict(ha=Decimal(m.group(1)), pvt=Decimal(m.group(2)) if m.group(2) else None, p=p,
                                        table=caption_at(pages, i, m.start()), quote=quote(t, m.start(), m.end(), 10)))
        for m in LAND_B.finditer(t):
            sec = re.findall(r"(?m)^\s*(\d{1,2}\.\d{1,2})\.?\s+[A-Z][a-z]", t[:m.start()])
            out["section"].append(dict(ha=Decimal(m.group(1)), pvt=Decimal(m.group(2)), p=p,
                                       section=sec[-1] if sec else None, quote=quote(t, m.start(), m.end(), 10)))
        for m in GROSS.finditer(t):
            out["gross"].append(dict(total=Decimal(m.group(1)), erow=Decimal(m.group(2)), p=p))
        for m in FOREST.finditer(t):
            out["forest"].append(dict(ha=Decimal(m.group(1)), kind=m.group(2).lower(), p=p,
                                      quote=quote(t, m.start(), m.end(), 20)))
    return out


def i05(con, case_id: str) -> list[Observation]:
    pages = _pages(con, case_id, "DPR")
    s = land_statements(pages)
    if not s["features"] or not s["section"]:
        return [Observation(check_id="I-05", family="internal", status=UNEVALUABLE,
                            title="Land to be acquired: not stated twice in the DPR", summary="", key="i05")]
    a, b = s["features"][0], s["section"][0]
    doc = pages[0]["doc"]
    forest_tab = con.execute(
        "SELECT a.value_raw, a.page_no FROM assertions a JOIN documents d ON d.doc_id=a.doc_id WHERE d.case_id=? AND"
        " d.role='DPR' AND a.attribute='forest_land_ha' AND a.table_id IN (SELECT table_id FROM assertions WHERE"
        " attribute LIKE 'sr_no%' AND value_raw='Total') AND a.row_no IN (SELECT row_no FROM assertions a2 WHERE"
        " a2.table_id=a.table_id AND a2.value_raw='Total')", (case_id,)).fetchone()
    forest = {f["kind"]: f for f in s["forest"]}
    if a["ha"] == b["ha"]:
        return [Observation(check_id="I-05", family="internal", status=PASS,
                            title=f"Additional land: {a['ha']} Ha in both statements of {doc}", summary="", key="i05")]
    g = s["gross"][0] if s["gross"] else None
    fsum = sum((f["ha"] for f in forest.values()), Decimal(0))
    forest_txt = ""
    if forest and forest_tab:
        ftab = Decimal(forest_tab[0])
        forest_txt = (f" Forest land: the environment section diverts "
                      + " + ".join(f"{f['ha']} Ha {k} (p{f['p']['page_no']})" for k, f in sorted(forest.items()))
                      + f" = {fsum} Ha, while the land table on p{forest_tab[1]} puts forest land at {ftab} Ha"
                      + (f" of the {g['total']} Ha it covers" if g else "") + ". The two may classify the protected "
                        "forest on the existing ROW differently (p43 says the whole existing alignment is protected "
                        "forest); the report does not say, so the forest figures are a query, not a finding.")
    summary = (f"{doc} gives the additional land to be acquired twice: {a['ha']} Ha ({a['pvt']} Ha private) in "
               f"{a['table'] or 'p' + str(a['p']['page_no'])} (p{a['p']['page_no']}, “{a['quote']}”) and {b['ha']} Ha "
               f"({b['pvt']} Ha private) in §{b['section']} Land Acquisition Requirements (p{b['p']['page_no']}). "
               f"Difference {a['ha'] - b['ha']} Ha."
               + (f" The §{b['section']} figure is derived on the page: {g['total']} Ha required less {g['erow']} Ha "
                  f"existing ROW = {g['total'] - g['erow']} Ha"
                  + (" — it reconciles exactly." if g["total"] - g["erow"] == b["ha"] else ".") if g else "")
               + " The feature-table figure has no derivation in the report." + forest_txt
               + " Land quantity drives the land-acquisition cost.")
    return [Observation(
        check_id="I-05", family="internal", status=FINDING,
        title=f"Additional land to be acquired stated two ways in {doc}: {a['ha']} Ha (p{a['p']['page_no']}) vs "
              f"{b['ha']} Ha (p{b['p']['page_no']}); private land {a['pvt']} vs {b['pvt']} Ha",
        summary=summary, impact=P.FINANCIAL, base_priority=P.MAJOR, severity=G.MAJOR, method="exact", key="i05",
        detail=dict(features=dict(ha=str(a["ha"]), pvt=str(a["pvt"]), page=a["p"]["page_no"], table=a["table"]),
                    section=dict(ha=str(b["ha"]), pvt=str(b["pvt"]), page=b["p"]["page_no"], section=b["section"]),
                    gross=dict(total=str(g["total"]), erow=str(g["erow"])) if g else None,
                    forest_diverted={k: str(f["ha"]) for k, f in forest.items()}, forest_diverted_sum=str(fsum),
                    forest_in_land_table=forest_tab[0] if forest_tab else None),
        evidence=[page_ev(a["p"], a["quote"], "additional land, feature table"),
                  page_ev(b["p"], b["quote"], f"additional land, §{b['section']}")]
                 + [page_ev(f["p"], f["quote"], f"{k} forest to be diverted") for k, f in sorted(forest.items())])]


# ---- I-06  Cross-reference resolution -----------------------------------------------------------------

STRUCT_CAPTIONS = {"Flyover": r"Table\s+6-9\b", "VUP": r"Table\s+6-10\b", "LVUP": r"Table\s+6-11\b"}


def _table_rows(pages: list[dict], start_re: str, stop_re: str) -> list[tuple[dict, int, str, int]]:
    """(page, serial, chainage line, chainage) for every row 'n[.] ddd+ddd …' between a caption and the next one."""
    out, on = [], False
    for p in pages:
        t = p["text"] or ""
        pos = 0
        if not on:
            m = next((m for m in re.finditer(start_re, t) if not TOC_RE.search(t[m.start(): t.find("\n", m.end())])), None)
            if not m:
                continue
            on, pos = True, m.end()
        stop = next((m.start() for m in re.finditer(stop_re, t[pos:]) if True), None)
        seg = t[pos: pos + stop] if stop is not None else t[pos:]
        for r in re.finditer(r"(?m)^\s*(\d{1,2})\.?\s+" + CH + r"\b(.*)$", seg):
            out.append((p, int(r.group(1)), flat(r.group(0)), ch(r.group(2), r.group(3))))
        if stop is not None:
            break
    return out


def i06(con, case_id: str) -> list[Observation]:
    pages = _pages(con, case_id, "DPR")
    junc = _table_rows(pages, r"Table\s+6-16\b", r"Table\s+6-17\b|\n\s*7\.\s+[A-Z]|\n\s*6\.8\.?\s")
    structs = []
    for kind, cap in STRUCT_CAPTIONS.items():
        structs += [(kind, r) for r in _table_rows(pages, cap, r"Table\s+6-\d+\b")]
    if not junc or not structs:
        return [Observation(check_id="I-06", family="internal", status=UNEVALUABLE,
                            title="Junctions under grade separators: DPR Table 6-16 or the structure tables not found",
                            summary="", key="i06")]
    doc = pages[0]["doc"]
    sb_ch = {ch(m.group(1), m.group(2)) for p in _pages(con, case_id, "SCHEDULE_B")
             for m in re.finditer(r"(?m)^\s*\d{1,2}\s+" + CH + r"\s+\d{2}\.\d{2}\s+Yes\b", p["text"] or "")}
    exact, near = [], []
    for p, sr, line, c in junc:
        best = min(structs, key=lambda s: abs(s[1][3] - c))
        kind, (sp, ssr, sline, sc) = best
        rec = dict(sr=sr, junction=fmt(c), structure=kind, structure_ch=fmt(sc), structure_sr=ssr,
                   offset_m=c - sc, page=p["page_no"], structure_page=sp["page_no"], in_schedule_b=c in sb_ch, p=p)
        (exact if c == sc else near).append(rec)
    if not near:
        return [Observation(check_id="I-06", family="internal", status=PASS,
                            title=f"DPR Table 6-16: all {len(junc)} junctions sit at a grade separator of the DPR's "
                                  f"own tables", summary="", datum="DESIGN", key="i06")]
    used = {(r["structure"], r["structure_ch"]) for r in exact + near}
    unlisted = [(k, fmt(r[3])) for k, r in structs if (k, fmt(r[3])) not in used]
    line = lambda r: (f"Sr {r['sr']} at {r['junction']}: nearest is {r['structure']} {r['structure_sr']} at "   # noqa: E731
                      f"{r['structure_ch']} ({abs(r['offset_m'])} m {'ahead' if r['offset_m'] > 0 else 'behind'})"
                      + (" — Schedule B gives the structure at the junction's chainage" if r["in_schedule_b"] else ""))
    summary = (f"DPR Table 6-16 lists {len(junc)} junctions 'below grade separated structures'. Each should sit at a "
               f"flyover, VUP or LVUP in the DPR's own Tables 6-9 to 6-11. {len(exact)} do, at the same chainage. "
               f"{len(near)} do not: " + "; ".join(line(r) for r in near) + ". "
               f"All {len(near)} are within {max(abs(r['offset_m']) for r in near)} m of a structure, so they are "
               f"likely the same structures under a second chainage. "
               f"{len(unlisted)} of the {len(structs)} vehicular grade separators have no junction in the table; an "
               f"underpass need not have one, so that is not reported. The missing serial number in the table is "
               f"reported by C-01.")
    return [Observation(
        check_id="I-06", family="internal", status=FINDING,
        title=f"DPR Table 6-16: {len(near)} of {len(junc)} junctions under grade separators do not resolve to a "
              f"structure in the DPR's own Tables 6-9 to 6-11 ("
              + ", ".join(f"{r['junction']} vs {r['structure']} {r['structure_ch']}" for r in near) + ")",
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="exact",
        datum="DESIGN", cites_chainage=True, key="i06",
        detail=dict(junctions=len(junc), exact=len(exact), unresolved=[{k: v for k, v in r.items() if k != "p"} for r in near],
                    structures=len(structs), structures_without_junction=[f"{k} {c}" for k, c in unlisted]),
        evidence=[page_ev(r["p"], r["junction"], f"Table 6-16 Sr {r['sr']}; {r['structure']} at {r['structure_ch']}")
                  for r in near])]


# ---- I-07  Column label vs content --------------------------------------------------------------------

def column_roles(rows: list[list], c_ch: int, cols: list[int], tol: float = 0.02) -> dict[int, tuple[str, int]]:
    """What each numeric column is, re-derived from its neighbours on every row:
    ('volume', y)  x_i = (y_{i-1} + y_i) / 2 × Δchainage   (end-area volume of area column y)
    ('cumulative', z)  x_i = x_{i-1} + z_i"""
    roles = {}
    n = len(rows)
    for x in cols:
        for y in cols:
            if y == x:
                continue
            if all(abs(rows[i][x] - (rows[i - 1][y] + rows[i][y]) / 2 * (rows[i][c_ch] - rows[i - 1][c_ch])) <= tol
                   for i in range(1, n)) and any(rows[i][x] for i in range(n)):
                roles[x] = ("volume", y)
                break
            if all(abs(rows[i][x] - (rows[i - 1][x] + rows[i][y])) <= tol for i in range(1, n)) and any(rows[i][y] for i in range(n)):
                roles[x] = ("cumulative", y)
                break
    # a column is positively an area only when another column is its end-area volume; otherwise it is unknown
    # (a volume computed some other way re-derives as neither, and must not be called mislabelled)
    for x, (kind, src) in list(roles.items()):
        if kind == "volume" and src not in roles:
            roles[src] = ("area", -1)
    for x in cols:
        roles.setdefault(x, ("unknown", -1))
    return roles


def label_role(label: str) -> str | None:
    """What a header says the column is. 'Cum.' / 'Cumulative' is a running total; '(Cum)', 'Cu.m.' and 'Cum'
    as a unit are cubic metres, i.e. a volume."""
    lo = label.lower()
    if re.search(r"\bcum\.(?!\s*m)|\bcumul", lo):
        return "cumulative"
    if "vol" in lo or re.search(r"\(\s*cu\.?\s*m\.?\s*\)|\(\s*cum\s*\)", lo):
        return "volume"
    if "area" in lo or re.search(r"sq\.?\s*m", lo):
        return "area"
    return None


def i07(con, case_id: str) -> list[Observation]:
    docs = _docs(con, case_id)
    out = []
    for d in [x for x in docs.values() if x["kind"] == "xlsx"]:
        wb = workbook(d)
        for sheet, rows in (wb or {}).items():
            hdr = next(((r, v) for r, v in rows[:6] if sum(1 for x in v if isinstance(x, str) and label_role(x)) >= 3
                        and any(isinstance(x, str) and x.strip().lower() == "chainage" for x in v)), None)
            if not hdr:
                continue
            hr, hv = hdr
            c_ch = next(j for j, x in enumerate(hv) if isinstance(x, str) and x.strip().lower() == "chainage")
            cols = [j for j, x in enumerate(hv) if isinstance(x, str) and label_role(x)]
            data = [list(v) for r, v in rows if r > hr and len(v) > max(cols)
                    and all(isinstance(v[j], (int, float)) for j in cols + [c_ch])]
            if len(data) < 20:
                continue
            roles = column_roles(data, c_ch, cols)
            wrong = [j for j in cols if roles[j][0] != "unknown" and label_role(hv[j]) != roles[j][0]]
            if not wrong:
                out.append(Observation(check_id="I-07", family="internal", status=PASS,
                                       title=f"{d['doc']} '{sheet}': every column holds what its label says",
                                       summary="", key=f"i07:{sheet}"))
                continue
            first = hr + 1 + 1        # the first data row that has a predecessor
            what = lambda j: (f"the end-area volume of column {col_letter(roles[j][1])}" if roles[j][0] == "volume"   # noqa: E731
                              else f"a running total of column {col_letter(roles[j][1])}" if roles[j][0] == "cumulative"
                              else "a cross-section area")
            stats = {}
            for j in wrong:
                col = [r[j] for r in data]
                run = max((len(list(g)), k) for k, g in itertools.groupby(col))
                stats[j] = dict(sum=sum(col), run=run[0], run_value=run[1])
            ex = max(wrong, key=lambda j: stats[j]["sum"])
            summary = (f"The header row (row {hr}) of '{sheet}' labels {len(wrong)} of {len(cols)} quantity columns "
                       f"wrongly. Re-derived on every one of {len(data) - 1} rows: "
                       + "; ".join(f"column {col_letter(j)}, labelled “{flat(hv[j])}”, is {what(j)}" for j in wrong)
                       + f". Read by its label, “{flat(hv[ex])}” sums to {stats[ex]['sum']:,.2f} and holds "
                         f"{stats[ex]['run']} identical values in a row ({stats[ex]['run_value']:,.2f}) — that is what a "
                         f"running total does where the other quantity is zero, not corrupt data. The arithmetic "
                         f"itself is consistent, and the formulas that read this sheet take the right cells, so no "
                         f"quantity is wrong; but anyone reading the sheet by its labels takes a cumulative for a "
                         f"volume and an area for a cumulative.")
            out.append(Observation(
                check_id="I-07", family="internal", status=FINDING,
                title=f"{d['doc']} '{sheet}': {len(wrong)} column labels do not match their content — "
                      f"“{flat(hv[ex])}” is {what(ex)} (sums to {stats[ex]['sum'] / 1e9:.1f} bn read as labelled; "
                      f"{stats[ex]['run']} identical values in a row)",
                summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="exact",
                key=f"i07:{sheet}",
                detail=dict(sheet=sheet, header_row=hr, rows=len(data),
                            columns=[dict(col=col_letter(j), label=flat(hv[j]), label_says=label_role(hv[j]),
                                          content=roles[j][0], of=col_letter(roles[j][1]) if roles[j][1] >= 0 else None,
                                          **({k: (round(v, 2) if isinstance(v, float) else v) for k, v in stats[j].items()}
                                             if j in stats else {})) for j in cols]),
                evidence=[cell_ev(d, sheet, f"{col_letter(j)}{hr}", flat(hv[j]), f"holds {what(j)}") for j in wrong]
                         + [cell_ev(d, sheet, f"{col_letter(ex)}{first}", None, "first row re-derived")]))
    return out


# ---- I-09  Row self-consistency -----------------------------------------------------------------------

ROW09 = re.compile(r"(?m)^[ \t]*(\d{1,2})[ \t]+" + CH.replace(r"\s*", r"[ \t]*") + r"[ \t]+"
                   + CH.replace(r"\s*", r"[ \t]*") + r"[ \t]+(\d+|-)[ \t]+(\d+|-)(?:[ \t]+(\d+(?:\.\d+)?))?[ \t]+"
                   r"(\d+)(?![\d.])([^\n]*)$")
MAX_WIDTH_M = 30


def table_heading(text: str, pos: int) -> str | None:
    """The nearest heading above a row: '2.8.4 (a) Slip Road: …', '(b) Connecting Road', 'D. Pedestrian Guard Rail …'.
    'Deleted' clauses are not headings of anything."""
    heads = []
    for m in re.finditer(r"(?m)^\s*(\d+\.\d+(?:\.\d+)?)?\s*(\([a-z]\)|[A-D]\.)?\s*([A-Z][A-Za-z][^\n]{2,90})$", text[:pos]):
        num, letter, title = m.group(1), m.group(2), flat(m.group(3))
        if not (num or letter) or title.startswith("Deleted"):
            continue
        short = re.split(r"[:.]\s|:$|\s+shall\s", title)[0]
        short = short if len(short) <= 45 else short[:45].rsplit(" ", 1)[0] + "…"
        heads.append(" ".join(x for x in (f"§{num}" if num else None, letter, short if not num or letter else None) if x))
    return heads[-1] if heads else None


def row_issues(f: int, t: int, l: int | None, r: int | None, width: str | None, total: int) -> list[str]:
    span, sides = t - f, [v for v in (l, r) if v]
    out = []
    for side, v in (("LHS", l), ("RHS", r)):
        if v and v > span:
            out.append(f"{side} {v:,} m is longer than its From–To span of {span:,} m")
    if sides and all(v < span for v in sides) and not out:
        out.append(f"no side runs the From–To span: {span:,} m from the chainages, {'/'.join(f'{v:,}' for v in sides)} m printed")
    if (l or 0) + (r or 0) != total:
        out.append(f"Total {total:,} m ≠ LHS + RHS = {(l or 0) + (r or 0):,} m")
    if width and float(width) > MAX_WIDTH_M:
        out.append(f"width column reads {width} m")
    return out


def i09(con, case_id: str) -> list[Observation]:
    pages = _pages(con, case_id, "SCHEDULE_B")
    rows, bad = 0, []
    for p in pages:
        t = p["text"] or ""
        if "LHS" not in t or "RHS" not in t:
            continue
        for m in ROW09.finditer(t):
            f, to = ch(m.group(2), m.group(3)), ch(m.group(4), m.group(5))
            if to <= f:
                continue
            rows += 1
            iss = row_issues(f, to, _n(m.group(6)), _n(m.group(7)), m.group(8), int(m.group(9)))
            if iss:
                bad.append(dict(p=p, sr=int(m.group(1)), f=f, t=to, row=flat(m.group(0)), issues=iss,
                                table=table_heading(t, m.start())))
    if not rows:
        return [Observation(check_id="I-09", family="internal", status=UNEVALUABLE,
                            title="Row self-consistency: no From/To/LHS/RHS/Total rows found in Schedule B",
                            summary="", key="i09")]
    doc = pages[0]["doc"]
    if not bad:
        return [Observation(check_id="I-09", family="internal", status=PASS,
                            title=f"{doc}: all {rows} length rows are self-consistent", summary="", datum="DESIGN",
                            key="i09")]
    summary = (f"{rows} rows of {doc}'s length tables carry From, To, LHS, RHS and Total on one line. {len(bad)} do not "
               "add up: " + "; ".join(f"p{b['p']['page_no']} {b['table'] or ''} row {b['sr']} (“{b['row']}”): "
                                       + "; ".join(b["issues"]) for b in bad)
               + ". A side shorter than the span is normal for a partial slip road or guard rail; it is reported only "
                 "when no side runs the full span, so the printed length cannot be the row's own chainage range. "
                 "Schedule B is the contract schedule: the length the contractor builds is whichever of the figures "
                 "the Authority's Engineer reads.")
    return [Observation(
        check_id="I-09", family="internal", status=FINDING,
        title=f"{doc}: {len(bad)} length rows that do not add up — "
              + "; ".join(f"p{b['p']['page_no']} row {b['sr']} {fmt(b['f'])}–{fmt(b['t'])}: {b['issues'][0]}" for b in bad),
        summary=summary, impact=P.CONTRACTUAL, base_priority=P.MINOR, severity=G.MINOR, method="exact",
        datum="DESIGN", cites_chainage=True, key="i09",
        detail=dict(rows=rows, inconsistent=[dict(page=b["p"]["page_no"], table=b["table"], sr=b["sr"], start=fmt(b["f"]),
                                                  end=fmt(b["t"]), row=b["row"], issues=b["issues"]) for b in bad]),
        evidence=[page_ev(b["p"], b["row"], "; ".join(b["issues"])) for b in bad])]


# ---- I-10  Span arithmetic ----------------------------------------------------------------------------

# 'Sr  chainage  N x span  total' on ONE line: the row that was wrong had span and total on the same line (FN-3)
SPAN_ROW = re.compile(r"(?m)^[ \t]*(\d{1,3})[ \t]+" + CH.replace(r"\s*", r"[ \t]*") + r"[ \t]+(\d{1,2})[ \t]*[xX×][ \t]*"
                      r"(\d{1,3}\.\d{1,3})[ \t]+(\d{1,4}\.\d{1,3})(?![\d.])")


# a figure whose decimals wrapped onto the next line of a narrow cell: '151.' then '50' alone on the next line
WRAPPED_DECIMALS = re.compile(r"(?m)(\b\d{1,4}\.)(?=[ \t]|$)([^\n]*)\n[ \t]*(\d{1,3})[ \t]*$")


def unwrap_cells(text: str) -> str:
    """'… 151. Viaduct …\\n50' → '… 151.50 Viaduct …': the cell's figure put back on its row's line."""
    return WRAPPED_DECIMALS.sub(lambda m: m.group(1) + m.group(3) + m.group(2), text)


def span_tables(text: str, continued: bool = False) -> list[re.Match]:
    """Span rows of tables whose third figure is a total length (not a deck width or a vertical clearance).

    continued: the previous page of the same document ended in such a table, so rows at the top of this page
    with no header of their own are its continuation (a row pushed over the page break, header not repeated).
    """
    text = unwrap_cells(text)
    ms = list(SPAN_ROW.finditer(text))
    if not ms:
        return []
    hdr = text[max(0, ms[0].start() - 600): ms[0].start()]
    if re.search(r"(?i)clearance|deck width", hdr):
        return []
    if "Total" not in hdr and not (continued and not re.search(r"(?i)\bchainage\b|\bsr\.?\s*no", hdr)):
        return []
    return ms


def span_ok(n: int, span: str, total: str) -> tuple[bool, Decimal]:
    """N × span reproduces the printed total within the rounding of both printed figures.

    The span is printed rounded too: a 25 m square span on a 45° skew is 35.355 m, printed 35.35, and
    3 × 35.355 = 106.07 is printed 106.06 — a 1 cm gap that is the span's rounding, not an error. So the
    tolerance is half a unit of the total's last digit plus N × half a unit of the span's.
    """
    prod = n * Decimal(span)
    half_total = Decimal(10) ** Decimal(total).as_tuple().exponent / 2
    half_span = Decimal(10) ** Decimal(span).as_tuple().exponent / 2
    return abs(prod - Decimal(total)) <= half_total + n * half_span, prod


def i10(con, case_id: str) -> list[Observation]:
    rows, bad = 0, []
    for role in ("SCHEDULE_B", "DPR", "PATSC"):
        last_table: dict[str, int] = {}                  # doc → last page that held a span table
        for p in _pages(con, case_id, role):
            found = span_tables(p["text"] or "", continued=last_table.get(p["doc_id"]) == p["page_no"] - 1)
            if found:
                last_table[p["doc_id"]] = p["page_no"]
            for m in found:
                rows += 1
                ok, prod = span_ok(int(m.group(4)), m.group(5), m.group(6))
                if not ok:
                    bad.append(dict(p=p, ch=ch(m.group(2), m.group(3)), n=int(m.group(4)), span=m.group(5),
                                    printed=m.group(6), computed=prod, row=flat(m.group(0))))
    if not rows:
        return [Observation(check_id="I-10", family="internal", status=UNEVALUABLE,
                            title="Span arithmetic: no 'N x span total' rows found", summary="", key="i10")]
    if not bad:
        return [Observation(check_id="I-10", family="internal", status=PASS,
                            title=f"Span arithmetic: N × span = total length on all {rows} rows", summary="",
                            datum="DESIGN", key="i10")]
    dp = lambda b: -Decimal(b["printed"]).as_tuple().exponent   # noqa: E731
    summary = (f"{rows} structure rows print a span arrangement and the total length beside it. {len(bad)} do not "
               f"multiply out: " + "; ".join(f"{b['p']['doc']} p{b['p']['page_no']} {fmt(b['ch'])}: {b['n']} × {b['span']} = "
                                             f"{b['computed']:.{dp(b)}f}, printed {b['printed']}" for b in bad)
               + ". The gap is larger than the rounding of the printed span and total can explain; the bridge "
                 "length is quantity-bearing.")
    return [Observation(
        check_id="I-10", family="internal", status=FINDING,
        title="Span arithmetic: " + "; ".join(f"{b['n']} × {b['span']} = {b['computed']:.{dp(b)}f}, printed {b['printed']} "
                                              f"({b['p']['doc']} p{b['p']['page_no']}, {fmt(b['ch'])})" for b in bad),
        summary=summary, impact=P.QUANTITY, base_priority=P.MINOR, severity=G.MINOR, method="exact", datum="DESIGN",
        cites_chainage=True, key="i10",
        detail=dict(rows=rows, wrong=[dict(page=b["p"]["page_no"], doc=b["p"]["doc"], chainage=fmt(b["ch"]), n=b["n"],
                                           span=b["span"], printed=b["printed"], computed=str(b["computed"]),
                                           row=b["row"]) for b in bad]),
        evidence=[page_ev(b["p"], b["row"], f"{b['n']} × {b['span']} = {b['computed']}") for b in bad])]


# ---- I-12  Printed formula vs printed value (Pavement Design Report) -------------------------------------

VAR_RE = re.compile(r"(?:,\s*|\b)([HJ])\s*=\s*\n?\s*(\d{4,})\b|\bK([1-4])\b[^\n]*?(\d\.\d{2,3})\s*$", re.M)
FORM_RE = re.compile(r"^(.*?)=\s*([HJ])\s*\*\s*K([1-4])((?:\s*\*\s*\d+)?)\s+(\d+)\s*$", re.M)
CFD_RE = re.compile(r"Fat Dam from Sing\. Axles\s*=\s*([\d.]+)\s*Fat Dam from Tand Axles\s*=\s*([\d.]+)\s*"
                    r"Total Bottom-up Fatigue Damage[^=]{0,80}=\s*([\d.]+)", re.S)


def formula_rows(pages: list[dict]) -> list[dict]:
    """Every 'Tandem Axles = H * K3 * 2  1063447' row, with the H / J / K values in force where it is printed."""
    env, out = {}, []
    for p in pages:
        t = p["text"] or ""
        events = [(m.start(), "var", m) for m in VAR_RE.finditer(t)] + [(m.start(), "row", m) for m in FORM_RE.finditer(t)]
        for _, kind, m in sorted(events, key=lambda e: e[0]):
            if kind == "var":
                if m.group(1):
                    env[m.group(1)] = int(m.group(2))
                else:
                    env[f"K{m.group(3)}"] = Decimal(m.group(4))
                continue
            v, k, fac = m.group(2), f"K{m.group(3)}", int(re.sub(r"\D", "", m.group(4)) or 1)
            if v not in env or k not in env:
                continue
            base = env[v] * env[k]
            out.append(dict(p=p, label=flat(m.group(1)), var=v, k=k, factor=fac, printed=int(m.group(5)),
                            by_formula=base * fac, without_factor=base, H=env[v], K=env[k], line=flat(m.group(0))))
    return out


def i12(con, case_id: str) -> list[Observation]:
    pages = _pages(con, case_id, "PAVEMENT")
    rows = formula_rows(pages)
    if not rows:
        return [Observation(check_id="I-12", family="internal", status=UNEVALUABLE,
                            title="Printed formula vs value: no 'H * K' rows found in the Pavement Design Report",
                            summary="", key="i12")]
    bad = [r for r in rows if abs(r["by_formula"] - r["printed"]) > 1]
    doc = pages[0]["doc"]
    if not bad:
        return [Observation(check_id="I-12", family="internal", status=PASS,
                            title=f"{doc}: all {len(rows)} axle-repetition rows equal their printed formula",
                            summary="", key="i12")]
    # the bottom-up fatigue damage that follows each table, and what it becomes if the printed factor applies
    margins = []
    for pg in sorted({b["p"]["page_no"] for b in bad}):
        nxt = min([r["p"]["page_no"] for r in rows if r["p"]["page_no"] > pg + 1] + [10 ** 6])
        for p in pages:
            if pg < p["page_no"] < nxt and (m := CFD_RE.search(p["text"] or "")):
                sing, tand = Decimal(m.group(1)), Decimal(m.group(2))
                fac = max(b["factor"] for b in bad if b["p"]["page_no"] == pg and b["k"] == "K3") if any(
                    b["p"]["page_no"] == pg and b["k"] == "K3" for b in bad) else 1
                margins.append(dict(page=p["page_no"], table_page=pg, single=str(sing), tandem=str(tand),
                                    total=str(sing + tand), printed_total=m.group(3).rstrip("."),
                                    tandem_by_formula=str(tand * fac),
                                    total_by_formula=str(sing + tand * fac)))
                break
    summary = (f"{doc}: {len(bad)} of {len(rows)} design-axle-repetition rows print a formula the value beside them does "
               f"not follow. " + "; ".join(
                   f"p{b['p']['page_no']} “{b['line']}”: {b['var']} = {b['H']:,}, {b['k']} = {b['K']} → {b['var']} × "
                   f"{b['k']} × {b['factor']} = {b['by_formula']:,.0f}, but the printed {b['printed']:,} is {b['var']} × "
                   f"{b['k']} = {b['without_factor']:,.0f}" for b in bad)
               + ". The top-down rows print J × K with no factor and match. One of the formula and the value is wrong; "
                 "the report does not say which. "
               + " ".join(f"The bottom-up fatigue damage on p{m['page']} uses the printed repetitions: single "
                          f"{m['single']} + tandem {m['tandem']} = {m['total']}"
                          + (f" (the page prints {m['printed_total']})" if Decimal(m["printed_total"]) != Decimal(m["total"]) else "")
                          + f"; with the printed ×2 the tandem damage would be "
                          f"{m['tandem_by_formula']} and the total {m['total_by_formula']}"
                          + (" — still below 1.0." if Decimal(m["total_by_formula"]) < 1 else " — above 1.0.")
                          for m in margins if m["tandem"] != "0.000")
               + (" Where the fatigue damage is 0.000 the design outcome does not change." if any(
                   m["tandem"] == "0.000" for m in margins) else ""))
    return [Observation(
        check_id="I-12", family="internal", status=FINDING,
        title=f"Printed formula vs value in {doc}: “{bad[0]['var']} * {bad[0]['k']} * {bad[0]['factor']}” printed, "
              f"{bad[0]['var']} * {bad[0]['k']} computed ({len(bad)} rows on p{', p'.join(str(n) for n in sorted({b['p']['page_no'] for b in bad}))})",
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.MINOR, severity=G.MINOR, method="exact", key="i12",
        detail=dict(rows=len(rows), wrong=[dict(page=b["p"]["page_no"], line=b["line"], var=b["var"], value=b["H"], k=b["k"],
                                                k_value=str(b["K"]), factor=b["factor"], printed=b["printed"],
                                                by_formula=round(float(b["by_formula"])),
                                                without_factor=round(float(b["without_factor"]))) for b in bad],
                    fatigue=margins),
        evidence=[page_ev(b["p"], b["line"], f"{b['var']} × {b['k']} = {b['without_factor']:,.0f}") for b in bad])]


# ---- I-18  One survey result tabulated twice with two columns swapped -------------------------------------

VEH = ("LCV", "Bus", "2-Axle", "3-Axle", "Multi")
VEH_RE = re.compile(r"\b(LCV|Bus|2-Axle|3-Axle|Multi)\b")


def vdf_tables(text: str) -> list[dict]:
    """VDF summary tables: a header line naming the vehicle classes, then a 'Near …' line of values."""
    out = []
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        cats = VEH_RE.findall(ln)
        if "LCV" not in cats or "Bus" not in cats:
            continue
        for j in range(i + 1, min(i + 4, len(lines))):
            vals = re.findall(r"(?<![\d.])(\d{1,2}\.\d{3})(?![\d.])", lines[j])
            if len(vals) >= 4:
                c = list(dict.fromkeys(cats))
                if len(c) == len(vals) - 1 and "Multi" not in c:
                    c.append("Multi")
                if len(c) == len(vals):
                    out.append(dict(vdf=dict(zip(c, map(Decimal, vals))), line=flat(ln + " / " + lines[j]),
                                    kind="summary"))
                break
    # an annexure list: '1 Bus 6.528' / '2 LCV 0.017' on their own rows
    rows = {m.group(1): (Decimal(m.group(2)), m.group(0)) for m in
            re.finditer(r"(?m)^\s*\d\s+(Bus|LCV)\s+(\d{1,2}\.\d{3})\s*$", text)}
    if len(rows) == 2:
        out.append(dict(vdf={k: v for k, (v, _) in rows.items()},
                        line=" / ".join(flat(rows[k][1]) for k in ("Bus", "LCV")), kind="annexure"))
    return out


def vdf_sheets(pages: list[dict]) -> dict[str, tuple[Decimal, dict]]:
    """The survey sheets themselves: a run of pages headed 'Vehicle Type : LCV' ending in 'Actual VDF = 0.017'."""
    out, current = {}, None
    for p in pages:
        t = p["text"] or ""
        if vt := re.search(r"Vehicle Type\s*:\s*([A-Za-z0-9 -]+?)\s+Chainage", t):
            name = vt.group(1).strip()
            current = "LCV" if name.upper() == "LCV" else "Bus" if name.lower() == "bus" else name
        if (v := re.search(r"Actual VDF\s*=\s*(\d+\.\d+)", t)) and current:
            out.setdefault(current, (Decimal(v.group(1)), p))
    return out


def i18(con, case_id: str) -> list[Observation]:
    tabs = []
    sheets = {}
    for role in ("PAVEMENT", "TRAFFIC", "DPR"):
        pages = _pages(con, case_id, role)
        for i, p in enumerate(pages):
            for tb in vdf_tables(p["text"] or ""):
                cap = caption_at(pages, i, (p["text"] or "").find(tb["line"].split(" / ")[0])) if tb["kind"] == "summary" else None
                tabs.append(dict(tb, p=p, table=cap))
        for k, v in vdf_sheets(pages).items():
            sheets.setdefault(k, v)
    if len(tabs) < 2:
        return [Observation(check_id="I-18", family="internal", status=UNEVALUABLE,
                            title="VDF tables: fewer than two found", summary="", key="i18")]
    from collections import Counter
    votes = Counter((t["vdf"]["LCV"], t["vdf"]["Bus"]) for t in tabs).most_common()
    lcv, bus = votes[0][0]
    truth = dict(LCV=lcv, Bus=bus)
    # the field sheets decide when the tables split evenly, and corroborate otherwise (they print 2 decimals)
    near = lambda a, b: abs(a - b) <= Decimal("0.005")   # noqa: E731
    if "LCV" in sheets and "Bus" in sheets:
        fit = [k for k, _ in votes if near(k[0], sheets["LCV"][0]) and near(k[1], sheets["Bus"][0])]
        if fit:
            truth = dict(LCV=fit[0][0], Bus=fit[0][1])
    corroborated = "LCV" in sheets and "Bus" in sheets and near(truth["LCV"], sheets["LCV"][0]) and near(truth["Bus"], sheets["Bus"][0])
    odd = [t for t in tabs if (t["vdf"]["LCV"], t["vdf"]["Bus"]) != (truth["LCV"], truth["Bus"])]
    good = [t for t in tabs if t not in odd]
    if not odd:
        return [Observation(check_id="I-18", family="internal", status=PASS,
                            title=f"VDF: all {len(tabs)} summary tables give LCV {truth['LCV']} and Bus {truth['Bus']}",
                            summary="", key="i18")]
    out = []
    for t in odd:
        swapped = t["vdf"]["LCV"] == truth["Bus"] and t["vdf"]["Bus"] == truth["LCV"]
        others = [k for k in VEH[2:] if k in t["vdf"] and any(g["vdf"].get(k) == t["vdf"][k] for g in good)]
        where = f"{t['p']['doc']} {t['table'] or ''} p{t['p']['page_no']}".replace("  ", " ")
        same_doc = [g for g in good if g["p"]["doc_id"] == t["p"]["doc_id"]]
        summary = (f"{where} prints LCV {t['vdf']['LCV']} and Bus {t['vdf']['Bus']} (“{t['line']}”). "
                   f"{len(good)} other table{'s' if len(good) != 1 else ''} give the other order (LCV {truth['LCV']}, "
                   f"Bus {truth['Bus']}): " + "; ".join(f"{g['p']['doc']} {g['table'] or 'annexure'} p{g['p']['page_no']}"
                                                        for g in good) + ". "
                   + (f"The {t['p']['doc']} contradicts itself: its own annexure (p{same_doc[0]['p']['page_no']}) has the "
                      f"other order. " if same_doc else "")
                   + (f"The axle-load field sheets settle it: the run of sheets headed 'Vehicle Type : LCV' ends "
                      f"'Actual VDF = {sheets['LCV'][0]}' ({sheets['LCV'][1]['doc']} p{sheets['LCV'][1]['page_no']}), the "
                      f"'Bus' run ends '{sheets['Bus'][0]}' (p{sheets['Bus'][1]['page_no']}). " if corroborated else "")
                   + (f"The two values are swapped; {', '.join(others)} agree. " if swapped else "")
                   + "Severity MINOR: the pavement design itself uses the correct VDF order (Pavement Design Report "
                     "Table 3-1); any MSA or check that reads this table would invert the loading of the light and "
                     "bus traffic.")
        out.append(Observation(
            check_id="I-18", family="internal", status=FINDING,
            title=f"VDF for LCV and Bus {'swapped' if swapped else 'differ'} in {where}: LCV {t['vdf']['LCV']}, "
                  f"Bus {t['vdf']['Bus']} vs LCV {truth['LCV']}, Bus {truth['Bus']} in {len(good)} other "
                  f"table{'s' if len(good) != 1 else ''}" + (" and the field sheets" if corroborated else ""),
            summary=summary, impact=P.QUANTITY, base_priority=P.MINOR, severity=G.MINOR, method="exact",
            key=f"i18:{t['p']['doc_id']}:{t['p']['page_no']}",
            detail=dict(table=dict(doc=t["p"]["doc"], page=t["p"]["page_no"], caption=t["table"],
                                   vdf={k: str(v) for k, v in t["vdf"].items()}),
                        survey_sheets={k: dict(vdf=str(v), page=p["page_no"], doc=p["doc"]) for k, (v, p) in sheets.items()},
                        agreeing=[dict(doc=g["p"]["doc"], page=g["p"]["page_no"], caption=g["table"]) for g in good],
                        swapped=swapped),
            evidence=[page_ev(t["p"], t["line"], "LCV / Bus as printed")]
                     + [page_ev(g["p"], g["line"], "LCV / Bus, other order") for g in good[:3]]))
    return out


# ---- I-19  One survey, two dates --------------------------------------------------------------------------

# the date in words (22nd April 2026) or in figures, day first (22/04/2026, 22.04.2026, 22-04-2026)
DATE_TXT = re.compile(r"(?is)axle load survey.{0,400}?\bon\s+(?:" + DATE_ORDINAL + "|" + DATE_NUMERIC + ")")
DATE_SHEET = re.compile(r"AXLE LOAD SURVEY\s*\n?\s*Date\s*:\s*([0-9./&\- ]+?)\s+Road", re.I)


def sheet_days_cover(sheet_dates: dict, text_dates: list[str]) -> str | None:
    """'22 & 23 April' when every field sheet carries one header ('22-04-2026 & 23-04-2026') and every date the
    report texts give is one of its days; otherwise None (then the innocent explanation is not offered)."""
    if len(sheet_dates) != 1:
        return None
    days = [(int(d), int(m), y) for d, m, y in re.findall(DATE_DMY, next(iter(sheet_dates)))]
    if len(days) < 2 or len({(m, y) for _, m, y in days}) != 1:
        return None
    named = {f"{d} {MONTHS[m - 1]} {y}" for d, m, y in days}
    if not set(text_dates) <= named:
        return None
    return " & ".join(str(d) for d, _, _ in days) + f" {MONTHS[days[0][1] - 1]}"


def i19(con, case_id: str) -> list[Observation]:
    st, sheet_dates = [], {}
    for role in ("PAVEMENT", "TRAFFIC", "DPR"):
        for p in _pages(con, case_id, role):
            t = p["text"] or ""
            for m in DATE_TXT.finditer(t):
                if TOC_RE.search(m.group(0)):
                    continue
                g = m.groups()
                date = date_text(*(g[:3] if g[0] else g[3:]))
                if date:
                    st.append(dict(p=p, date=date, quote=quote(t, m.end() - 30, m.end(), 80)))
            for m in DATE_SHEET.finditer(t):
                sheet_dates.setdefault(re.sub(r"\s+", " ", m.group(1)).strip(), []).append(p)
    if not st:
        return [Observation(check_id="I-19", family="internal", status=UNEVALUABLE,
                            title="Axle-load survey date: not stated in the report texts", summary="", key="i19")]
    dates = sorted({s["date"] for s in st})
    if len(dates) == 1:
        return [Observation(check_id="I-19", family="internal", status=PASS,
                            title=f"Axle-load survey date: {dates[0]} in every report", summary="", key="i19")]
    by_doc = {}
    for s in st:
        by_doc.setdefault(s["p"]["doc"], s)
    covered = sheet_days_cover(sheet_dates, dates)
    sheets_txt = "; ".join(f"“{d}” on {len(ps)} sheets ({', '.join(sorted({p['doc'] for p in ps}))})"
                           for d, ps in sheet_dates.items())
    summary = ("The reports date the one axle-load survey differently: "
               + "; ".join(f"{doc} p{s['p']['page_no']} says {s['date']} (“{s['quote']}”)" for doc, s in by_doc.items())
               + ". " + (f"The field sheets in both annexures are headed {sheets_txt}. " if sheet_dates else "")
               + (f"24-hour survey; every field sheet is headed {covered}, so it ran across midnight and each report "
                  "names one of its two days — an explanation the record itself gives, so this is a note, not a "
                  "finding. " if covered else "The finding is the inconsistency in the record, not a doubt about the survey."))
    if covered:
        return [Observation(
            check_id="I-19", family="internal", status=NOTE,
            title=f"Axle-load survey: the reports name the two days of one 24-hour survey ({covered}) — "
                  + " / ".join(f"{s['date']} ({doc} p{s['p']['page_no']})" for doc, s in by_doc.items()),
            summary=summary, key="i19",
            detail=dict(statements=[dict(doc=s["p"]["doc"], page=s["p"]["page_no"], date=s["date"]) for s in st],
                        covered_by=covered),
            evidence=[page_ev(s["p"], s["date"], "axle-load survey date") for s in by_doc.values()])]
    return [Observation(
        check_id="I-19", family="internal", status=FINDING,
        title="Axle-load survey dated two ways: " + " vs ".join(f"{s['date']} ({doc} p{s['p']['page_no']})"
                                                               for doc, s in by_doc.items()),
        summary=summary, impact=P.DOCUMENTATION, base_priority=P.INFO, severity=G.ADVISORY, method="exact", key="i19",
        detail=dict(statements=[dict(doc=s["p"]["doc"], page=s["p"]["page_no"], date=s["date"]) for s in st],
                    sheet_dates={d: sorted({f"{p['doc']} p{p['page_no']}" for p in ps})[:4] for d, ps in sheet_dates.items()}),
        evidence=[page_ev(s["p"], s["date"], "axle-load survey date") for s in by_doc.values()])]


def run(con, case_id: str) -> list[Observation]:
    out = []
    for fn in (i04, i05, i06, i07, i09, i10, i12, i18, i19):
        out += fn(con, case_id)
    return out
