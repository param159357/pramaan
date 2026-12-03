"""P-16 (answer sheet P-14)  Divided-carriageway profile divergence is explained by the structure record.

Most Plan & Profile sheets print one FRL band, and P-01 rebuilds it from the Vertical Curve Report to a few
millimetres. A few sheets print two — PRO. FRL AT LHS and PRO. FRL AT RHS — and there one band leaves the
VCR by metres. That is only innocent if a structure carries one carriageway away from the other. This check
proves it, and fails if any part of the proof does not hold:

  1. on every divided sheet one band still follows the VCR (within RESIDUAL_LIMIT_MM): the alignment the
     VCR describes is intact, and only the other carriageway departs;
  2. every run of departing stations contains a flyover from the structure record (Cost Estimate grade
     separator sheet), and no run is left without one;
  3. where the DPR's flyover table names the side the flyover is built on, it is the departing side;
  4. every run overlaps the issued TCS Schedule segment that holds the flyover; how far the run reaches
     beyond that segment (merge and diverge tapers, Schedule B note 2) is reported, not hidden.
"""
from __future__ import annotations

import re
from collections import defaultdict

from app.model.normalise import CH_TEXT
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.rules import geometric as G
from app.validate.data import doc_labels
from app.validate.geometry import RESIDUAL_LIMIT_MM, _fmt_ch, _num, load_pvis

BANDS = {"frl_lhs_m": "LHS", "frl_rhs_m": "RHS"}
CH_RE = re.compile(r"\b" + CH_TEXT + r"\b")


def _side_from_dpr(con, case_id: str, chainage: int) -> tuple[str | None, dict | None]:
    """LHS / RHS for a flyover, from the DPR text that follows its chainage ('… Only LHS')."""
    pat = f"{chainage // 1000}+{chainage % 1000:03d}"
    for p in con.execute("SELECT p.doc_id, p.page_no, p.text, COALESCE(d.role_label, d.filename) doc FROM pages p"
                         " JOIN documents d ON d.doc_id=p.doc_id WHERE d.case_id=? AND d.role='DPR'"
                         " ORDER BY p.page_no", (case_id,)):
        t = re.sub(r"\s+", " ", p["text"] or "")
        if "flyover" not in t.lower():
            continue
        i = t.find(pat)
        if i == -1:
            continue
        nxt = CH_RE.search(t, i + len(pat))
        seg = t[i:nxt.start() if nxt else i + 200]
        m = re.search(r"\b(LHS|RHS)\b", seg)
        if m:
            return m.group(1), dict(doc_id=p["doc_id"], doc=p["doc"], page_no=p["page_no"],
                                    value=seg.strip()[:120], note="DPR flyover table: side built", confidence=1.0)
    return None, None


def run(con, case_id: str) -> list[Observation]:
    labels = doc_labels(con, case_id)
    pvis = load_pvis(con, case_id, labels)
    common = dict(check_id="P-16", family="technical", key="divided-vs-structures", datum="DESIGN")
    # the two bands of every divided sheet, first sheet's reading of each station
    bands: dict[str, dict[int, tuple[float, dict]]] = {b: {} for b in BANDS}
    every: dict[str, list[tuple[int, float, dict]]] = {b: [] for b in BANDS}    # every sheet's own reading
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type='PROFILE_STATION' AND"
                         " attribute IN ('frl_lhs_m','frl_rhs_m') ORDER BY ch_from_m, page_no", (case_id,)):
        v = _num(a["value_norm"])
        if v is None:
            continue
        every[a["attribute"]].append((a["ch_from_m"], v, dict(a, doc=labels.get(a["doc_id"]))))
        if a["ch_from_m"] not in bands[a["attribute"]]:
            bands[a["attribute"]][a["ch_from_m"]] = (v, dict(a, doc=labels.get(a["doc_id"])))
    if not any(bands.values()):
        return []
    if len(pvis) < 2:
        return [Observation(status=UNEVALUABLE, title="Divided-carriageway profile not checked: no VCR loaded",
                            summary="Load the Curve Report's VCR sheets.", **common)]
    # residuals, per band, per sheet
    res: dict[str, list[dict]] = {}
    for attr, side in BANDS.items():
        rr = G.rederive(pvis, [(ch, v) for ch, (v, _) in sorted(bands[attr].items())])
        res[side] = [dict(ch=r.chainage, mm=r.mm, page=bands[attr][r.chainage][1]["page_no"],
                          a=bands[attr][r.chainage][1]) for r in rr]
    # per-sheet statistics use each sheet's own readings (a station printed on two sheets counts on both)
    per_sheet: dict[str, list[dict]] = {}
    for attr, side in BANDS.items():
        prof = G.Profile(pvis)
        per_sheet[side] = [dict(page=a["page_no"], mm=(v - prof.z(ch)) * 1000) for ch, v, a in every[attr]
                           if prof.z(ch) is not None]
    pages = sorted({r["page"] for rs in per_sheet.values() for r in rs})
    sheet_rows, intact_fail = [], []
    for pg in pages:
        row = dict(page=pg)
        for side, rs in per_sheet.items():
            on = [r for r in rs if r["page"] == pg]
            if on:
                row[side] = dict(stations=len(on), max_mm=round(max(abs(r["mm"]) for r in on), 1),
                                 over=sum(abs(r["mm"]) > RESIDUAL_LIMIT_MM for r in on))
        follows = [s for s in BANDS.values() if s in row and row[s]["over"] == 0]
        row["follows_vcr"] = follows
        if not follows:
            intact_fail.append(pg)
        sheet_rows.append(row)
    # runs of departing stations (consecutive 20 m stations on one side)
    runs = []
    for side, rs in res.items():
        cur: list[dict] = []
        for r in rs:
            if abs(r["mm"]) > RESIDUAL_LIMIT_MM:
                if cur and r["ch"] - cur[-1]["ch"] > 40:
                    runs.append((side, cur))
                    cur = []
                cur.append(r)
        if cur:
            runs.append((side, cur))
    # structure record: flyovers, and the issued TCS Schedule segment that holds each
    fly = {}
    for a in con.execute("SELECT a.* FROM assertions a WHERE a.case_id=? AND a.entity_type='FLYOVER' AND"
                         " a.attribute='design_chainage'", (case_id,)):
        typ = con.execute("SELECT value_raw FROM assertions WHERE record_id=? AND attribute='structure_type'",
                          (a["record_id"],)).fetchone()
        ch = _num(a["value_raw"])
        if ch is not None and typ is not None and "flyover" in str(typ[0]).lower():
            size = con.execute("SELECT value_raw FROM assertions WHERE record_id=? AND attribute='size'",
                               (a["record_id"],)).fetchone()
            fly[int(ch)] = dict(a=dict(a, doc=labels.get(a["doc_id"])), size=size[0] if size else None)
    tcs = [dict(r) for r in con.execute(
        "SELECT a.value_raw code, a.ch_from_m, a.ch_to_m, a.doc_id, a.page_no, a.bbox, a.attribute, a.sheet, a.cell,"
        " a.confidence FROM assertions a JOIN documents d ON d.doc_id=a.doc_id WHERE a.case_id=? AND"
        " d.role='TCS_SCHEDULE' AND a.entity_type='TCS_SEGMENT' AND a.attribute='tcs_code'", (case_id,))]
    run_rows, problems, evidence = [], [], []
    for side, rs in runs:
        a, b = rs[0]["ch"], rs[-1]["ch"]
        worst = max(rs, key=lambda r: abs(r["mm"]))
        inside = [c for c in fly if a <= c <= b]
        row = dict(side=side, start=_fmt_ch(a), end=_fmt_ch(b), stations=len(rs), max_mm=round(abs(worst["mm"]), 1),
                   worst_at=_fmt_ch(worst["ch"]), pages=sorted({r["page"] for r in rs}),
                   flyover=[_fmt_ch(c) for c in inside])
        evidence.append(ev(worst["a"], note=f"FRL at {side}: {worst['mm']:+.0f} mm from the VCR profile"))
        if not inside:
            problems.append(f"{side} {row['start']}–{row['end']} departs by up to {row['max_mm']:,.0f} mm with no "
                            f"flyover in the structure record")
        for c in inside:
            evidence.append(ev(fly[c]["a"], note=f"flyover {fly[c]['size'] or ''} in the structure record"))
            built, sev = _side_from_dpr(con, case_id, c)
            row["dpr_side"] = built
            if sev:
                evidence.append(sev)
            if built and built != side:
                problems.append(f"flyover {_fmt_ch(c)} is built on the {built} per the DPR, but the {side} band departs")
            seg = next((t for t in tcs if t["ch_from_m"] <= c <= t["ch_to_m"]), None)
            if seg:
                row["tcs_segment"] = f"{seg['code']} {_fmt_ch(seg['ch_from_m'])}–{_fmt_ch(seg['ch_to_m'])}"
                row["beyond_segment_m"] = [max(0, seg["ch_from_m"] - a), max(0, b - seg["ch_to_m"])]
                if b < seg["ch_from_m"] or a > seg["ch_to_m"]:
                    problems.append(f"{side} run {row['start']}–{row['end']} does not overlap {row['tcs_segment']}")
        run_rows.append(row)
    unused = [c for c in fly if not any(a2 <= c <= b2 for _, rs in runs for a2, b2 in [(rs[0]["ch"], rs[-1]["ch"])])]
    if intact_fail:
        problems.append(f"on sheet{'s' if len(intact_fail) > 1 else ''} {', '.join(map(str, intact_fail))} neither "
                        f"band follows the VCR")
    detail = dict(sheets=sheet_rows, runs=run_rows, flyovers=[_fmt_ch(c) for c in sorted(fly)],
                  flyovers_without_divided_band=[_fmt_ch(c) for c in unused], limit_mm=RESIDUAL_LIMIT_MM)
    per_page = ", ".join(f"p{r['page']} {max(r[s]['max_mm'] for s in BANDS.values() if s in r):,.0f} mm" for r in sheet_rows)
    if problems:
        return [Observation(status=FINDING, cites_chainage=True,
                            title="Divided-carriageway profile departs from the VCR where the structure record does "
                                  "not explain it: " + "; ".join(problems[:3]),
                            summary="; ".join(problems), detail=detail, evidence=evidence[:12], **common)]
    runs_txt = "; ".join(
        f"{r['side']} band {r['start']}–{r['end']} ({r['stations']} stations, up to {r['max_mm']:,.0f} mm) holds the "
        f"flyover at {', '.join(r['flyover'])}"
        + (f", built on the {r['dpr_side']} per the DPR" if r.get("dpr_side") else "")
        + (f"; it reaches {r['beyond_segment_m'][0]} m before and {r['beyond_segment_m'][1]} m beyond "
           f"{r['tcs_segment']}" if r.get("tcs_segment") else "")
        for r in run_rows)
    return [Observation(
        status=PASS, cites_chainage=True, method="tolerance",
        title=(f"Divided-carriageway sheets: profile departs from the VCR only at the {len(run_rows)} flyovers in the "
               f"structure record ({', '.join(f for r in run_rows for f in r['flyover'])}); the other band follows "
               f"the VCR on all {len(sheet_rows)} sheets"),
        summary=(f"Largest departure per sheet: {per_page}. {runs_txt}. On every divided sheet the other "
                 f"carriageway's band stays within {RESIDUAL_LIMIT_MM:g} mm of the VCR, so the alignment the VCR "
                 f"describes is intact."
                 + (f" Flyovers with no divided band on the drawings: {', '.join(detail['flyovers_without_divided_band'])}."
                    if unused else "")),
        detail=detail, evidence=evidence[:12], **common)]
