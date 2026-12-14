"""Schedule D technical checks: the governing manual and the design speed.

T-01  Governing manual named consistently. Schedule D defines "the Manual" once in its body and once in
      Annexure-I. If the two definitions name different IRC manuals, every later "as per the Manual" in the
      contract has two meanings. The lane configuration in the title decides which one fits.
T-02  Design speed across documents. Every statement of the design-speed basis is collected with its
      quote; the finding is the specific disagreement between them, not the mere fact that they differ in
      wording.
T-03  Design speed on the alignment vs Schedule D Annexure-II. Curves the Curve Report designs at 80 km/h
      that lie outside every declared 80 km/h section, grouped into stretches. The datum of the Annexure-II
      table is not printed on it, so it is decided from the evidence: both readings (design, and existing
      carried through datum_map) are scored against the curves, and the check refuses to run if neither
      reading is clearly better.
T-08  Curve improvements (Schedule B §2.3.1) vs the declared sections. An improvement outside every
      declared section is reported only if the alignment designs it below 100 km/h; one designed at
      100 km/h needs no deviation, and saying otherwise would be a false finding.
"""
from __future__ import annotations

import re
from pathlib import Path

from app import config
from app.model.datum import DatumMap, DatumUnknown
from app.model.normalise import CH_DEC3, NUM_GROUPED, grouped_number
from app.observe import guidance as G
from app.observe import priority as P
from app.observe.observation import FINDING, NOTE, PASS, UNEVALUABLE, Observation, ev
from app.validate.data import curve_report_gap, doc_labels
from app.validate.drawings import _hips, ch_dec, num

CH_PAIR = re.compile(r"\b" + CH_DEC3 + r"\b")
SPEED = re.compile(r"\b(\d{2,3})\s*km\s*/?\s*p?h\b", re.I)
SP_CODE = re.compile(r"IRC\s*:?\s*SP\s*:?\s*(\d{2,3})\s*[-–]?\s*((?:19|20)\d{2})?", re.I)
DEFINES_MANUAL = re.compile(r"refer+ed\s+to\s+(?:herein\s+)?as\s+(?:the\s+)?[“\"‘']?\s*manuals?\b", re.I)
MANUAL_WORD = re.compile(r"\bManuals?\b")
LANES = {"73": "two-laning", "84": "four-laning", "87": "six-laning"}
TITLE_LANES = re.compile(r"(\d)\s*-?\s*Lane\s+to\s+(\d)\s*-?\s*Lane", re.I)
CLEAR_MARGIN = 0.25      # the winning datum reading must agree on ≥ 25 points more of the curves


# ---- shared reads -----------------------------------------------------------------------------

def _pages(con, case_id: str, role: str) -> list[dict]:
    return [dict(r) for r in con.execute(
        "SELECT p.doc_id, p.page_no, p.text, d.path, COALESCE(d.role_label, d.filename) doc FROM pages p"
        " JOIN documents d ON d.doc_id=p.doc_id WHERE d.case_id=? AND d.role=? ORDER BY p.page_no",
        (case_id, role))]


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _bbox(path: str | None, page_no: int, needle: str) -> str | None:
    """Where a quoted phrase sits on the page, for the evidence viewer. None if not found."""
    if not path or not Path(path).exists() or not path.lower().endswith(".pdf"):
        return None
    try:
        import pymupdf
        with pymupdf.open(path) as d:
            hits = d[page_no - 1].search_for(needle)
    except Exception:          # evidence location is a convenience; the quote is the evidence
        return None
    if not hits:
        return None
    x0 = min(h.x0 for h in hits); y0 = min(h.y0 for h in hits)
    x1 = max(h.x1 for h in hits); y1 = max(h.y1 for h in hits)
    return f"[{x0:.1f}, {y0:.1f}, {x1:.1f}, {y1:.1f}]"


def _quote_ev(p: dict, quote: str, needle: str | None, note: str) -> dict:
    # box the whole quoted clause where the page has it, so the box covers every line the quote spans;
    # the defining phrase alone is the fallback
    bbox = _bbox(p.get("path"), p["page_no"], quote) if quote else None
    if not bbox and needle:
        bbox = _bbox(p.get("path"), p["page_no"], needle)
    return dict(doc_id=p["doc_id"], doc=p["doc"], page_no=p["page_no"], value=quote, note=note,
                bbox=bbox, confidence=1.0)


def _fmt(m: float) -> str:
    return f"{int(m // 1000)}+{m % 1000:06.2f}" if m % 1 else f"{int(m // 1000)}+{int(m % 1000):03d}"


def deviation_sections(con, case_id: str) -> tuple[list[dict], dict | None]:
    """Schedule D Annexure-II rows: [{sr, from, to, length, speed, ev}], and the table's first row cell."""
    rows: dict[str, dict] = {}
    for a in con.execute(
            "SELECT a.* FROM assertions a JOIN documents d ON d.doc_id=a.doc_id WHERE a.case_id=? AND"
            " d.role='SCHEDULE_D' AND a.entity_type='TABLE_ROW' ORDER BY a.table_id, a.row_no", (case_id,)):
        rows.setdefault(a["record_id"], {})[a["attribute"]] = dict(a)
    labels = doc_labels(con, case_id)
    out = []
    for rid, attrs in rows.items():
        text = " ".join(str(a["value_raw"] or "") for a in attrs.values())
        sp = SPEED.search(text)
        chs = CH_PAIR.findall(text)
        if not sp or len(chs) != 2:
            continue
        a, b = (int(x) * 1000 + float(y) for x, y in chs)
        cell = next((v for k, v in attrs.items() if CH_PAIR.search(str(v["value_raw"] or ""))), None)
        lng = next((v for k, v in attrs.items() if k.startswith("length")), None)
        cell = dict(cell, doc=labels.get(cell["doc_id"])) if cell else None
        sr = re.match(r"\s*(\d+)\b", str(cell["value_raw"])) if cell else None
        out.append(dict(sr=int(sr.group(1)) if sr else len(out) + 1, frm=a, to=b,
                        length=float(num(lng["value_raw"])) if lng and num(lng["value_raw"]) else None,
                        speed=int(sp.group(1)), ev=cell))
    out.sort(key=lambda r: r["frm"])
    return out, (out[0]["ev"] if out else None)


def curves(con, case_id: str) -> list[dict]:
    """Curve Report curves: number, start, end, PI, R, V, R_min — design datum."""
    labels = doc_labels(con, case_id)
    recs: dict[str, dict] = {}
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type='HORIZONTAL_CURVE'"
                         " ORDER BY record_id, row_no", (case_id,)):
        recs.setdefault(a["record_id"], {}).setdefault(a["attribute"], dict(a, doc=labels.get(a["doc_id"])))
    out = []
    for r in recs.values():
        need = ("start_station", "end_station", "design_speed", "radius")
        if not all(k in r for k in need):
            continue
        s, e = ch_dec(r["start_station"]["value_raw"]), ch_dec(r["end_station"]["value_raw"])
        if s is None or e is None:
            continue
        out.append(dict(no=r.get("number", {}).get("value_raw"), start=s, end=e,
                        pi=ch_dec(r["pi_station"]["value_raw"]) if "pi_station" in r else None,
                        v=int(float(num(r["design_speed"]["value_raw"]))),
                        R=float(num(r["radius"]["value_raw"])),
                        rmin=float(num(r["minimum_radius"]["value_raw"])) if "minimum_radius" in r else None,
                        attrs=r))
    return sorted(out, key=lambda c: c["start"])


def _overlaps(c: dict, a: float, b: float) -> bool:
    return c["start"] < b and c["end"] > a


def _inside_any(c: dict, secs: list[tuple[float, float]]) -> bool:
    return any(c["start"] >= a - 1 and c["end"] <= b + 1 for a, b in secs)


def decide_datum(con, case_id: str, secs: list[dict], cs: list[dict]) -> tuple[str | None, dict]:
    """Which datum the Annexure-II chainages are on, decided from the curves. Returns (datum, scores)."""
    dmap = DatumMap.load(con, case_id)
    readings: dict[str, list[tuple[float, float]]] = {"DESIGN": [(s["frm"], s["to"]) for s in secs]}
    try:
        readings["EXISTING"] = [(dmap.convert(int(s["frm"]), "EXISTING", "DESIGN"),
                                 dmap.convert(int(s["to"]), "EXISTING", "DESIGN")) for s in secs]
        if any(a is None or b is None for a, b in readings["EXISTING"]):
            del readings["EXISTING"]
    except DatumUnknown:
        pass
    slow = [c for c in cs if c["v"] < 100]
    fast = [c for c in cs if c["v"] >= 100]
    scores = {}
    for name, iv in readings.items():
        inside = sum(_inside_any(c, iv) for c in slow)
        clash = sum(any(_overlaps(c, a, b) for a, b in iv) for c in fast)
        scores[name] = dict(slow_inside=inside, slow_total=len(slow), fast_overlapping=clash, fast_total=len(fast),
                            score=round((inside / len(slow) if slow else 0) - (clash / len(fast) if fast else 0), 3))
    ranked = sorted(scores, key=lambda k: scores[k]["score"], reverse=True)
    if not ranked:
        return None, scores
    if len(ranked) > 1 and scores[ranked[0]]["score"] - scores[ranked[1]]["score"] < CLEAR_MARGIN:
        return None, scores
    return ranked[0], scores


# ---- T-01 ------------------------------------------------------------------------------------

def manual_definitions(con, case_id: str) -> list[Observation]:
    pages = _pages(con, case_id, "SCHEDULE_D")
    if not pages:
        return []
    defs = []
    for p in pages:
        t = p["text"] or ""
        for m in DEFINES_MANUAL.finditer(t):
            back = t[max(0, m.start() - 450):m.start()]
            codes = list(SP_CODE.finditer(back))
            if not codes:
                continue
            c = codes[-1]
            sent_a = max(back.rfind("\n\n"), back.rfind(". "), back.rfind(")\n"))
            # quote from the manual's title (a clause letter or the sentence start) to the defining phrase
            start = max(0, m.start() - 450) + max(0, c.start() - 160)
            title = re.search(r"(?:\b[a-z]\)\s*|\(\s*[a-z]\s*\)\s*|\b\d\s+)?(?:The\s+)?(?:Four laning|Manual)\b",
                              t[start:m.end()])
            q0 = start + title.start() if title else start
            quote = _flat(t[q0:m.end()])
            defs.append(dict(page=p, code=c.group(1), year=c.group(2), quote=quote,
                             needle=_flat(m.group(0))))
    codes = sorted({d["code"] for d in defs})
    uses = sum(len(MANUAL_WORD.findall(p["text"] or "")) for p in pages)
    m = TITLE_LANES.search(" ".join(p["text"] or "" for p in pages[:2]))
    target = {"2": "73", "4": "84", "6": "87"}.get(m.group(2)) if m else None
    if len(codes) < 2:
        if not defs:
            return [Observation(check_id="T-01", family="technical", status=UNEVALUABLE,
                                title="Governing manual: no definition of 'the Manual' found in Schedule D",
                                summary="No 'referred to as the Manual' phrase with an IRC:SP code was found.",
                                key="none")]
        d = defs[0]
        return [Observation(check_id="T-01", family="technical", status=PASS,
                            title=f"Schedule D names one governing manual: IRC:SP:{d['code']} ({len(defs)} definitions)",
                            summary=f"“{d['quote']}”", key="one", method="pattern",
                            evidence=[_quote_ev(d["page"], d["quote"], d["needle"], "definition of the Manual")])]
    # the plainest definition of each manual: the shortest quote that names it
    by_code = {c: min((d for d in defs if d["code"] == c), key=lambda d: len(d["quote"])) for c in codes}
    wrong = [c for c in codes if target and c != target]
    lane = {"73": "Two Laning", "84": "Four Laning", "87": "Six Laning"}
    proj = f"{m.group(1)}-lane to {m.group(2)}-lane" if m else "this project"
    title = (f"Schedule D defines “the Manual” as two different IRC manuals: "
             + " and ".join(f"IRC:SP:{c} ({LANES.get(c, '?')})" for c in codes)
             + (f" — the project is {proj}, so IRC:SP:{target} governs" if target else ""))
    summary = (" · ".join(f"p{by_code[c]['page']['page_no']}: “{by_code[c]['quote']}”" for c in codes)
               + f". Schedule D uses the word “Manual” {uses} times, each now ambiguous"
               + (f"; the body clause names the {LANES.get(wrong[0])} manual for a {proj} project." if wrong else "."))
    return [Observation(
        check_id="T-01", family="technical", status=FINDING, title=title, summary=summary,
        impact=P.CONTRACTUAL, base_priority=P.CRITICAL, severity=G.CRITICAL, method="pattern", key="two-manuals",
        detail=dict(definitions=[dict(page=d["page"]["page_no"], code=f"IRC:SP:{d['code']}", year=d["year"],
                                      scope=LANES.get(d["code"]), quote=d["quote"]) for d in defs],
                    project_lanes=proj, governing=f"IRC:SP:{target}" if target else None,
                    out_of_scope=[f"IRC:SP:{c}" for c in wrong], uses_of_manual_in_schedule_d=uses),
        evidence=[_quote_ev(by_code[c]["page"], by_code[c]["quote"], by_code[c]["needle"],
                            f"defines the Manual as IRC:SP:{c} ({lane.get(c, '')})") for c in codes])]


# ---- T-02 ------------------------------------------------------------------------------------

STATEMENTS = [  # (role, regex over flattened page text, label)
    ("SCHEDULE_B", r"designed for a design speed of (\d+) kmph[^.]*?except at locations where the design speed is restricted",
     "baseline {0} km/h, restricted only where Schedule D says"),
    ("SCHEDULE_D", r"design speed is restricted at (\d+) kmph in few sections", "{0} km/h “in few sections”"),
    ("SCHEDULE_D", r"Vertical profile has been designed for design speed of at least (\d+) kmph",
     "vertical profile “at least {0} km/h”"),
    ("DPR", r"Design Speed (\d+)\s*-\s*(\d+) kmph", "{0}–{1} km/h"),
    ("DPR", r"designed for design speed of at least (\d+) kmph", "“at least {0} km/h”"),
]


def design_speed_statements(con, case_id: str, secs: list[dict], cs: list[dict]) -> list[Observation]:
    found = []
    for role, pat, label in STATEMENTS:
        for p in _pages(con, case_id, role):
            m = re.search(pat, _flat(p["text"] or ""), re.I)
            if m:
                found.append(dict(role=role, page=p, label=label.format(*m.groups()), quote=m.group(0),
                                  speeds=[int(g) for g in m.groups()]))
                break
    if len(found) < 2 or not secs:
        return [Observation(check_id="T-02", family="technical", status=UNEVALUABLE,
                            title="Design speed across documents: too few statements found to compare",
                            summary=f"{len(found)} design-speed statements found; Annexure-II rows: {len(secs)}.",
                            key="few")]
    lo, hi = config.PROJECT_EXTENT_DESIGN
    total = hi - lo
    tot_re = re.compile(r"Total Length \(m\)\s*(" + NUM_GROUPED + ")")
    tot = next((tot_re.search(p["text"] or "") for p in _pages(con, case_id, "SCHEDULE_D")
                if tot_re.search(p["text"] or "")), None)
    printed = grouped_number(tot.group(1)) if tot else None
    computed = sum(s["to"] - s["frm"] for s in secs)
    share = computed / total
    few = next((f for f in found if "few sections" in f["label"]), None)
    slow_curves = sum(1 for c in cs if c["v"] < 100)
    parts = [f"{f['page']['doc']} p{f['page']['page_no']}: {f['label']}" for f in found]
    title = ("Design speed stated four ways: " if len(found) >= 4 else "Design speed stated differently: ") + \
        f"Schedule B 100 km/h except declared sections; Schedule D “80 in few sections” while its Annexure-II " \
        f"declares {len(secs)} sections, {computed:,.0f} m = {share:.0%} of the project at 80 km/h; DPR “80–100” and “at least 80”"
    summary = (" · ".join(parts) + (f". Annexure-II prints a total of {printed:,.0f} m" if printed else ". Annexure-II")
               + f"; its rows add to {computed:,.0f} m "
               f"of the {total:,} m project ({share:.1%}). "
               + (f"{slow_curves} of {len(cs)} Curve Report curves are designed below 100 km/h. " if cs else
                  f"Curve Report curves not counted: {curve_report_gap(con, case_id) or 'none read'}. ")
               + f"A contract that calls 44% of its length “few sections” and a DPR that states the "
               f"basis as “at least 80” describe a different standard from Schedule B's 100 km/h baseline.")
    if not few:
        summary = " · ".join(parts)
    # One standard stated in compatible words: a baseline that defers to Schedule D, Schedule D declaring the lower
    # speed and listing its sections, and the other statements naming only those two speeds. 'Few' for 44 % is
    # wording, not a second standard: a note, not a finding.
    base = next((f for f in found if f["role"] == "SCHEDULE_B"), None)
    speeds = {v for f in found for v in f["speeds"]}
    if base and few and speeds <= {base["speeds"][0], few["speeds"][0]}:
        return [Observation(
            check_id="T-02", family="technical", status=NOTE,
            title=f"Design speed: {base['speeds'][0]} km/h baseline, {few['speeds'][0]} km/h in Schedule D's "
                  f"{len(secs)} declared sections ({computed:,.0f} m, {share:.0%} of the project, which Schedule D "
                  f"calls “few sections”); every statement is compatible",
            summary=" · ".join(parts) + f". Annexure-II rows add to {computed:,.0f} m of the {total:,} m project "
                    f"({share:.1%}). No statement names a speed outside {sorted(speeds)}.",
            key="statements", datum="DESIGN",
            detail=dict(statements=[dict(doc=f["page"]["doc"], page=f["page"]["page_no"], says=f["label"],
                                         quote=f["quote"]) for f in found],
                        annexure_sections=len(secs), annexure_printed_m=printed, annexure_rows_m=computed,
                        project_m=total, share_pct=round(share * 100, 2)),
            evidence=[_quote_ev(f["page"], f["quote"], f["quote"][:60], f["label"]) for f in found])]
    return [Observation(
        check_id="T-02", family="technical", status=FINDING, title=title, summary=summary,
        impact=P.CONTRACTUAL, base_priority=P.MINOR, method="pattern", key="statements", datum="DESIGN",
        detail=dict(statements=[dict(doc=f["page"]["doc"], page=f["page"]["page_no"], says=f["label"],
                                     quote=f["quote"]) for f in found],
                    annexure_sections=len(secs), annexure_printed_m=printed, annexure_rows_m=computed,
                    project_m=total, share_pct=round(share * 100, 2), curves_below_100=slow_curves,
                    curves_total=len(cs)),
        evidence=[_quote_ev(f["page"], f["quote"], f["quote"][:60], f["label"]) for f in found])]


# ---- T-03 ------------------------------------------------------------------------------------

def _drawn(hips: dict, pi: float | None) -> dict:
    """The drawing HIP block within 3 m of a curve's PI: its V and e%, or {}."""
    if pi is None:
        return {}
    best = None
    for doc in hips.values():
        for st, h in doc.items():
            d = abs(ch_dec(st) - pi)
            if d <= 3 and (best is None or d < best[0]):
                best = (d, h)
    if not best:
        return {}
    h = best[1]
    return dict(V=h["design_speed_kmph"][0]["value_norm"] if h.get("design_speed_kmph") else None,
                e=h["superelevation_pct"][0]["value_raw"] if h.get("superelevation_pct") else None)


def undeclared_stretches(con, case_id: str, secs: list[dict], cs: list[dict], datum: str | None,
                         scores: dict) -> list[Observation]:
    common = dict(check_id="T-03", family="technical", key="alignment-vs-annex-ii")
    if not secs or not cs:
        return [Observation(status=UNEVALUABLE, title="Design speed on the alignment not compared: "
                            + ("no Schedule D Annexure-II table" if not secs
                               else curve_report_gap(con, case_id) or "no curve read from the Curve Report"),
                            summary="Both Schedule D Annexure-II and the Curve Report are needed.", **common)]
    if datum is None:
        return [Observation(status=UNEVALUABLE,
                            title="Design speed on the alignment not compared: the datum of Schedule D Annexure-II "
                                  "cannot be decided from the evidence",
                            summary=f"Neither reading agrees clearly better with the curves: {scores}.",
                            detail=dict(datum_scores=scores), **common)]
    if datum != "DESIGN":
        dmap = DatumMap.load(con, case_id)
        iv = [(dmap.convert(int(s["frm"]), datum, "DESIGN"), dmap.convert(int(s["to"]), datum, "DESIGN")) for s in secs]
    else:
        iv = [(s["frm"], s["to"]) for s in secs]
    labels = doc_labels(con, case_id)
    hips = _hips(con, case_id, labels)
    # stretches: consecutive below-100 curves outside every section, not separated by a 100 km/h curve
    groups, cur = [], []
    for c in cs:
        out = c["v"] < 100 and not _inside_any(c, iv) and not any(_overlaps(c, a, b) for a, b in iv)
        if out:
            cur.append(c)
        elif cur and (c["v"] >= 100 or _inside_any(c, iv)):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    dn = scores[datum]
    datum_note = (f"Annexure-II prints no datum; read as {datum} chainage because {dn['slow_inside']} of "
                  f"{dn['slow_total']} curves below 100 km/h fall inside a declared section and "
                  f"{dn['fast_overlapping']} of {dn['fast_total']} curves at 100 km/h overlap one"
                  + "".join(f"; read as {k}, {v['slow_inside']} inside and {v['fast_overlapping']} overlapping"
                            for k, v in scores.items() if k != datum) + ".")
    if not groups:
        return [Observation(status=PASS, datum="DESIGN", cites_chainage=True,
                            title=f"Every curve designed below 100 km/h lies inside a Schedule D Annexure-II "
                                  f"section ({dn['slow_inside']} of {dn['slow_total']})",
                            summary=datum_note, detail=dict(datum_scores=scores), **common)]
    # the 100 km/h minimum radius the consultant states next to every 100 km/h curve
    r100 = sorted(c["rmin"] for c in cs if c["v"] == 100 and c["rmin"])
    rmin100 = max(set(r100), key=r100.count) if r100 else None
    rows = []
    for g in groups:
        a, b = g[0]["start"], g[-1]["end"]
        prev = max((s for s in secs if s["to"] <= a), key=lambda s: s["to"], default=None)
        nxt = min((s for s in secs if s["frm"] >= b), key=lambda s: s["frm"], default=None)
        rows.append(dict(start=_fmt(round(a, 2)), end=_fmt(round(b, 2)), length_m=round(b - a, 2),
                         curves=[dict(no=c["no"], start=_fmt(round(c["start"], 2)), end=_fmt(round(c["end"], 2)),
                                      R=c["R"], V_report=c["v"], V_drawing=_drawn(hips, c["pi"]).get("V"),
                                      e_drawing=_drawn(hips, c["pi"]).get("e"),
                                      R_ge_Rmin_100=(c["R"] >= rmin100) if rmin100 else None) for c in g],
                         gap_to_previous_section_m=round(a - prev["to"], 1) if prev else None,
                         gap_to_next_section_m=round(nxt["frm"] - b, 1) if nxt else None))
    total = sum(r["length_m"] for r in rows)
    n_c = sum(len(g) for g in groups)
    mismatch = [c for r in rows for c in r["curves"] if c["V_drawing"] and num(c["V_drawing"]) != str(c["V_report"])]
    all_c = [c for r in rows for c in r["curves"]]
    radius_ok = sum(1 for c in all_c if c["R_ge_Rmin_100"])
    near = [r for r in rows if r["gap_to_next_section_m"] is not None and r["gap_to_next_section_m"] < 50
            or r["gap_to_previous_section_m"] is not None and r["gap_to_previous_section_m"] < 50]
    caveat = (f" Every one of the {len(all_c)} curves has R ≥ {rmin100:g} m, the 100 km/h minimum the Curve Report "
              f"itself states — so the radius would carry 100 km/h, and the open question is whether superelevation "
              f"and transitions (designed for 80) would; drawn e% is listed per curve."
              if rmin100 and radius_ok == len(all_c) else
              (f" {radius_ok} of {len(all_c)} curves have R ≥ {rmin100:g} m, the 100 km/h minimum." if rmin100 else ""))
    if near:
        caveat += (" " + "; ".join(f"{r['start']}–{r['end']} ends within {min(x for x in (r['gap_to_next_section_m'], r['gap_to_previous_section_m']) if x is not None):g} m "
                                    f"of a declared section, so it may be that section's boundary drawn short" for r in near) + ".")
    return [Observation(
        status=FINDING, datum="DESIGN", cites_chainage=True,
        title=(f"{len(rows)} stretches, {total:,.0f} m designed at 80 km/h and not declared in Schedule D "
               f"Annexure-II ({n_c} curves)"),
        summary=("; ".join(f"{r['start']}–{r['end']} ({r['length_m']:,.0f} m, curve"
                           f"{'s' if len(r['curves']) > 1 else ''} {', '.join(str(c['no']) for c in r['curves'])})"
                           for r in rows)
                 + f". Length runs from the start of the first 80 km/h curve to the end of the last in each "
                   f"stretch, so it is a lower bound. {datum_note}"
                 + (f" Drawings disagree on V at {len(mismatch)} curves." if mismatch else
                    f" The drawings' HIP blocks show 80 km/h at all {sum(1 for c in all_c if c['V_drawing'])} of these curves they carry.")
                 + caveat),
        impact=P.CONTRACTUAL, base_priority=P.MAJOR, severity=G.MAJOR, method="exact",
        magnitude=dict(length_m=total), detail=dict(stretches=rows, total_m=total, datum_scores=scores),
        evidence=[ev(c["attrs"]["design_speed"], note=f"curve {c['no']} at {c['v']} km/h, outside every declared section")
                  for g in groups for c in g][:10] + ([ev(secs[0]["ev"], note="Schedule D Annexure-II")] if secs[0]["ev"] else []),
        **{k: v for k, v in common.items()})]


# ---- T-08 ------------------------------------------------------------------------------------

def improvements(con, case_id: str) -> list[dict]:
    rows: dict[str, dict] = {}
    for a in con.execute(
            "SELECT a.* FROM assertions a JOIN documents d ON d.doc_id=a.doc_id WHERE a.case_id=? AND"
            " d.role='SCHEDULE_B' AND a.entity_type='TABLE_ROW' ORDER BY a.table_id, a.row_no", (case_id,)):
        rows.setdefault(a["record_id"], {})[a["attribute"]] = dict(a)
    labels = doc_labels(con, case_id)
    out = []
    for attrs in rows.values():
        kind = str(attrs.get("type_of_deficiency", {}).get("value_raw") or "")
        if "curve" not in kind.lower() or "ch_from" not in attrs or "ch_to" not in attrs:
            continue
        a, b = ch_dec(attrs["ch_from"]["value_raw"]), ch_dec(attrs["ch_to"]["value_raw"])
        if a is None or b is None:
            continue
        out.append(dict(sr=attrs.get("sr_no", {}).get("value_raw"), frm=a, to=b, kind=kind,
                        remark=attrs.get("remarks", {}).get("value_raw"),
                        ev=dict(attrs["ch_from"], doc=labels.get(attrs["ch_from"]["doc_id"]))))
    return sorted(out, key=lambda r: r["frm"])


def improvements_vs_deviation(con, case_id: str, secs: list[dict], cs: list[dict], datum: str | None) -> list[Observation]:
    imps = improvements(con, case_id)
    common = dict(check_id="T-08", family="technical", key="improvements")
    if not imps or not secs or datum != "DESIGN":
        return [Observation(status=UNEVALUABLE, title="Curve improvements not compared with Schedule D Annexure-II",
                            summary=("No Schedule B curve-improvement table." if not imps else
                                     "No Annexure-II table, or its datum is not the design datum."), **common)]
    iv = [(s["frm"], s["to"]) for s in secs]
    rows, bad = [], []
    for imp in imps:
        sec = next((s for s in secs if imp["frm"] >= s["frm"] - 1 and imp["to"] <= s["to"] + 1), None)
        on = [c for c in cs if _overlaps(c, imp["frm"], imp["to"])]
        vs = sorted({c["v"] for c in on})
        row = dict(sr=imp["sr"], stretch=f"{_fmt(imp['frm'])}–{_fmt(imp['to'])}",
                   declared_in=f"Annexure-II row {sec['sr']}" if sec else None,
                   curves=[dict(no=c["no"], R=c["R"], V=c["v"], R_min=c["rmin"]) for c in on], V=vs)
        rows.append(row)
        if not sec and any(v < 100 for v in vs):
            bad.append((imp, row))
    outside = [r for r in rows if not r["declared_in"]]
    if bad:
        return [Observation(
            status=FINDING, datum="DESIGN", cites_chainage=True,
            title=(f"{len(bad)} Schedule B curve improvement{'s' if len(bad) > 1 else ''} designed below 100 km/h "
                   f"but not declared in Schedule D Annexure-II: " + ", ".join(r["stretch"] for _, r in bad)),
            summary="; ".join(f"{r['stretch']}: curves " + ", ".join(f"{c['no']} R {c['R']:g} m at {c['V']} km/h"
                                                                     for c in r["curves"]) for _, r in bad),
            impact=P.CONTRACTUAL, base_priority=P.MAJOR, method="exact", detail=dict(improvements=rows),
            evidence=[ev(i["ev"], note="Schedule B §2.3.1 curve improvement") for i, _ in bad], **common)]
    note = ""
    if outside:
        note = " " + "; ".join(
            f"{r['stretch']} lies outside every declared section, but the alignment designs it at "
            + ", ".join(f"{c['V']} km/h (curve {c['no']}, R {c['R']:g} m"
                    + (f" ≥ R_min {c['R_min']:g} m)" if c['R_min'] is not None else ", R_min not stated)")
                    for c in r["curves"])
            + ", so no deviation needs declaring" for r in outside) + "."
    return [Observation(
        status=PASS, datum="DESIGN", cites_chainage=True,
        title=(f"Curve improvements: {len(rows) - len(outside)} of {len(rows)} lie inside a declared 80 km/h section; "
               f"{len(outside)} outside {'is' if len(outside) == 1 else 'are'} designed at 100 km/h"),
        summary=(f"Schedule B §2.3.1 lists {len(rows)} sharp-curve improvements “with design speed of at least "
                 f"80 kmph”.{note}"),
        detail=dict(improvements=rows), method="exact",
        evidence=[ev(i["ev"], note="Schedule B §2.3.1") for i in imps if
                  any(r["stretch"].startswith(_fmt(i["frm"])) and not r["declared_in"] for r in rows)], **common)]


def run(con, case_id: str) -> list[Observation]:
    out = manual_definitions(con, case_id)
    secs, _ = deviation_sections(con, case_id)
    cs = curves(con, case_id)
    datum, scores = decide_datum(con, case_id, secs, cs) if secs and cs else (None, {})
    out += design_speed_statements(con, case_id, secs, cs)
    out += undeclared_stretches(con, case_id, secs, cs, datum, scores)
    out += improvements_vs_deviation(con, case_id, secs, cs, datum)
    return out
