"""Four checks the answer sheet expects to PASS (build plan §6.4).

P-09  quantity × rate = amount on every priced abstract row of the cost estimate
P-10  Schedule C road-sign category subtotals ('Total: N') equal the sum of their rows
P-11  chainage + reverse chainage = the seeded constant, per datum (datum_map sum_invariant)
P-12  alignment length from the KMZ chainage-marker coordinates vs the chainage span

A pass is stated with its counts; anything that does not hold is a finding with its cells.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from app.model.datum import DatumMap
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.validate.data import doc_labels


def _rows(con, case_id: str, entity_type: str) -> dict[str, dict[str, dict]]:
    """record_id → attribute → assertion row (with 'doc' label), in source order."""
    labels = doc_labels(con, case_id)
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type=?"
                         " ORDER BY sheet, row_no, record_id", (case_id, entity_type)):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        out[a["record_id"]][a["attribute"]] = a
    return out


def _f(a: dict | None) -> float | None:
    if not a:
        return None
    try:
        return float(a["value_norm"] if a["value_norm"] is not None else a["value_raw"])
    except (TypeError, ValueError):
        return None


# ---- P-09 ---------------------------------------------------------------------------------------

def p09(con, case_id: str) -> list[Observation]:
    rows = _rows(con, case_id, "PRICED_ROW")
    if not rows:
        return []
    bad, sheets, zero = [], defaultdict(int), 0
    for rid, at in rows.items():
        q, r, a = _f(at.get("quantity")), _f(at.get("rate")), _f(at.get("amount_rs"))
        if None in (q, r, a):
            continue
        sheets[at["quantity"]["sheet"]] += 1
        zero += (a == 0)
        if abs(q * r - a) > max(1.0, abs(a) * 1e-6):       # Rs 1, or a millionth of the amount
            bad.append((at, q, r, a))
    n = sum(sheets.values())
    detail = dict(rows=n, sheets=dict(sorted(sheets.items())), zero_amount_rows=zero, tolerance="max(Rs 1, 1e-6 × amount)")
    if not n:
        return [Observation(check_id="P-09", family="internal", status=UNEVALUABLE, key="p09",
                            title="Quantity × rate = amount not checked: no priced row with all three numbers was read",
                            summary=f"{len(rows)} priced row(s) found, none with quantity, rate and amount all numeric.")]
    if not bad:
        return [Observation(
            check_id="P-09", family="internal", status=PASS,
            title=f"Quantity × rate = amount on all {n} priced abstract rows, zero errors ({len(sheets)} sheets)",
            summary=(f"Every row under a Quantity / Rate / Amount header with three numbers was recomputed "
                     f"({zero} of them priced at zero). Column-numbering rows (1 | 2 | 3 …) are skipped, "
                     f"not read as data."),
            method="exact", key="p09", detail=detail)]
    return [Observation(
        check_id="P-09", family="internal", status=FINDING,
        title=f"Quantity × rate ≠ amount on {len(bad)} of {n} priced abstract rows",
        summary="; ".join(f"{at['quantity']['sheet']} r{at['quantity']['row_no']}: {q:g} × {r:g} = {q * r:,.2f}, "
                          f"stated {a:,.2f}" for at, q, r, a in bad[:6]),
        impact=P.FINANCIAL, base_priority=P.MINOR, method="exact", key="p09",
        detail=dict(detail, errors=[dict(sheet=at["quantity"]["sheet"], row=at["quantity"]["row_no"], quantity=q,
                                         rate=r, amount=a, computed=round(q * r, 2)) for at, q, r, a in bad]),
        evidence=[ev(at["amount_rs"], note="stated amount") for at, *_ in bad[:20]])]


# ---- P-10 ---------------------------------------------------------------------------------------

SECTION_RE = re.compile(r"^(I|II|III|IV|V-I|V-II|VI|VII|VIII|IX|X)\s+(\S.*)$")
TOTAL_RE = re.compile(r"^Total\s*:\s*(\d+)\s*$")
# serial, text, number, optional remark starting with a letter — or serial + number alone
ROW_RE = re.compile(r"^(\d{1,2})\s+(.+?)\s(\d+)(?:\s+[A-Za-z(].*)?$")
BARE_RE = re.compile(r"^(\d{1,2})\s+(\d+)$")


def signage_sections(pages: list[tuple[int, str]]) -> list[dict]:
    """Road-sign categories from page text: heading, rows (serial, count, page), printed total."""
    out, cur = [], None
    for page_no, text in pages:
        for line in (text or "").splitlines():
            line = line.strip()
            m = SECTION_RE.match(line)
            if m:
                cur = dict(heading=f"{m.group(1)} {m.group(2)}", page=page_no, rows=[], total=None)
                continue
            if cur is None:
                continue
            m = TOTAL_RE.match(line)
            if m:
                cur["total"], cur["total_page"] = int(m.group(1)), page_no
                out.append(cur)
                cur = None
                continue
            m = BARE_RE.match(line) or ROW_RE.match(line)
            if m:
                cur["rows"].append(dict(serial=int(m.group(1)), count=int(m.group(m.lastindex)), page=page_no,
                                        line=line))
    return out


def p10(con, case_id: str) -> list[Observation]:
    docs = con.execute("SELECT doc_id, role_label FROM documents WHERE case_id=? AND role='SCHEDULE_C'"
                       " ORDER BY filename", (case_id,)).fetchall()
    out = []
    for d in docs:
        pages = [(r["page_no"], r["text"]) for r in con.execute(
            "SELECT page_no, text FROM pages WHERE doc_id=? ORDER BY page_no", (d["doc_id"],))]
        # only the road-sign schedule: from its 'Road Signs Number' header to the last 'Total:'
        start = next((p for p, t in pages if re.search(r"Road Signs\s+Number", t or "")), None)
        if start is None:
            continue
        secs = signage_sections([(p, t) for p, t in pages if p >= start])
        if not secs:
            continue
        rows = [dict(category=s["heading"], printed=s["total"], computed=sum(r["count"] for r in s["rows"]),
                     rows_with_number=len(s["rows"]), page=s["total_page"]) for s in secs]
        bad = [r for r in rows if r["printed"] != r["computed"]]
        evidence = [dict(doc_id=d["doc_id"], doc=d["role_label"], page_no=r["page"], value=f"Total: {r['printed']}",
                         note=r["category"], confidence=0.9) for r in rows]
        totals = ", ".join(str(r["printed"]) for r in rows)
        if not bad:
            out.append(Observation(
                check_id="P-10", family="internal", status=PASS,
                title=f"Road-sign subtotals: all {len(rows)} category totals equal the sum of their rows — {d['role_label']}",
                summary=f"Printed totals {totals}; each recomputed from the numbered rows of its category.",
                method="pattern", key=f"p10:{d['role_label']}", detail=dict(categories=rows), evidence=evidence))
        else:
            out.append(Observation(
                check_id="P-10", family="internal", status=FINDING,
                title=f"Road-sign subtotals: {len(bad)} of {len(rows)} category totals ≠ Σ of their rows — {d['role_label']}",
                summary="; ".join(f"{r['category']}: printed {r['printed']}, rows give {r['computed']}" for r in bad[:6]),
                impact=P.QUANTITY, base_priority=P.MINOR, method="pattern", key=f"p10:{d['role_label']}",
                detail=dict(categories=rows), evidence=evidence))
    return out


# ---- P-11 ---------------------------------------------------------------------------------------

def p11(con, case_id: str) -> list[Observation]:
    dmap = DatumMap.load(con, case_id)
    labels = doc_labels(con, case_id)
    groups: dict[tuple, list] = defaultdict(list)
    for base, datum in (("existing", "EXISTING"), ("design", "DESIGN")):
        k = dmap.invariants.get((datum, f"{datum}_REVERSE"))
        if k is None:
            continue
        rows =con.execute(
            "SELECT a.doc_id, a.sheet, a.row_no, a.cell, a.value_raw, a.value_norm, a.confidence,"
            " b.cell AS rev_cell, b.value_raw AS rev_raw, b.value_norm AS rev_norm"
            " FROM assertions a JOIN assertions b ON a.record_id=b.record_id AND a.case_id=b.case_id"
            " WHERE a.case_id=? AND a.attribute=? AND b.attribute=? ORDER BY a.sheet, a.row_no",
            (case_id, f"{base}_chainage", f"{base}_reverse_chainage")).fetchall()
        for r in rows:
            groups[(labels.get(r["doc_id"], r["doc_id"]), r["sheet"], base, datum, k)].append(dict(r))
    out = []
    for (doc, sheet, base, datum, k), rows in sorted(groups.items()):
        res = []
        for r in rows:
            try:
                s = float(r["value_norm"]) + float(r["rev_norm"])
            except (TypeError, ValueError):
                continue
            res.append((r, s))
        bad = [(r, s) for r, s in res if abs(s - k) > 0.5]
        where = f"{doc} · {sheet}"
        if not bad:
            out.append(Observation(
                check_id="P-11", family="internal", status=PASS,
                title=f"{base.capitalize()} + reverse chainage = {k:,} on {len(res)}/{len(res)} rows — {where}",
                summary=f"The {datum.lower()} chainage and its reverse chainage add to the seeded constant {k:,} on every row.",
                method="exact", datum=datum, key=f"p11:{sheet}:{base}", detail=dict(constant=k, rows=len(res))))
        else:
            out.append(Observation(
                check_id="P-11", family="internal", status=FINDING,
                title=f"{base.capitalize()} + reverse chainage ≠ {k:,} on {len(bad)} of {len(res)} rows — {where}",
                summary="; ".join(f"row {r['row_no']}: {r['value_raw']} + {r['rev_raw']} = {s:,.0f}" for r, s in bad[:6]),
                impact=P.DOCUMENTATION, base_priority=P.MINOR, method="exact", datum=datum, cites_chainage=True,
                key=f"p11:{sheet}:{base}", detail=dict(constant=k, rows=len(res), bad=[
                    dict(row=r["row_no"], chainage=r["value_raw"], reverse=r["rev_raw"], sum=s) for r, s in bad]),
                evidence=[dict(doc_id=r["doc_id"], doc=doc, sheet=sheet, cell=r["cell"], value=r["value_raw"],
                               note=f"+ {r['rev_cell']} {r['rev_raw']} = {s:,.0f}", confidence=r["confidence"] or 1.0)
                          for r, s in bad[:20]]))
    return out


# ---- P-12 ---------------------------------------------------------------------------------------

R_MEAN = 6_371_008.8                     # IUGG mean Earth radius (m)
WGS84_A, WGS84_F = 6_378_137.0, 1 / 298.257223563
P12_TOLERANCE = 0.001                    # 0.1 % of the span


def haversine(lon1, lat1, lon2, lat2, r: float = R_MEAN) -> float:
    l1, f1, l2, f2 = map(math.radians, (lon1, lat1, lon2, lat2))
    h = math.sin((f2 - f1) / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin((l2 - l1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def ellipsoidal(lon1, lat1, lon2, lat2) -> float:
    """WGS84, local meridian / prime-vertical radii — mm-accurate over a 100 m step."""
    e2 = WGS84_F * (2 - WGS84_F)
    phi = math.radians((lat1 + lat2) / 2)
    s2 = math.sin(phi) ** 2
    m = WGS84_A * (1 - e2) / (1 - e2 * s2) ** 1.5
    n = WGS84_A / math.sqrt(1 - e2 * s2)
    return math.hypot(m * math.radians(lat2 - lat1), n * math.cos(phi) * math.radians(lon2 - lon1))


def p12(con, case_id: str) -> list[Observation]:
    labels = doc_labels(con, case_id)
    by_doc: dict[str, list] = defaultdict(list)
    for rid, at in _rows(con, case_id, "ALIGNMENT_MARKER").items():
        ch, lon, lat = _f(at.get("chainage")), _f(at.get("longitude")), _f(at.get("latitude"))
        if None not in (ch, lon, lat):
            by_doc[at["chainage"]["doc_id"]].append((ch, lon, lat, at["chainage"]))
    out = []
    for doc_id in sorted(by_doc, key=lambda d: labels.get(d, d)):
        pts = sorted(by_doc[doc_id], key=lambda p: p[0])
        if len(pts) < 2:
            continue
        span = pts[-1][0] - pts[0][0]
        sph = sum(haversine(a[1], a[2], b[1], b[2]) for a, b in zip(pts, pts[1:]))
        ell = sum(ellipsoidal(a[1], a[2], b[1], b[2]) for a, b in zip(pts, pts[1:]))
        steps = [haversine(a[1], a[2], b[1], b[2]) - (b[0] - a[0]) for a, b in zip(pts, pts[1:])]
        rel = (sph - span) / span
        sd = math.sqrt(sum(x * x for x in steps) / len(steps))
        detail = dict(markers=len(pts), first=pts[0][3]["value_raw"], last=pts[-1][3]["value_raw"],
                      chainage_span_m=round(span), length_sphere_m=round(sph, 1), length_wgs84_m=round(ell, 1),
                      difference_pct=round(rel * 100, 4), wgs84_difference_pct=round((ell - span) / span * 100, 4),
                      step_max_abs_dev_m=round(max(map(abs, steps)), 1), step_rms_dev_m=round(sd, 2),
                      step_dev_sum_m=round(sum(steps), 1), tolerance_pct=P12_TOLERANCE * 100,
                      method="Σ great-circle distance between consecutive chainage markers, mean-Earth sphere "
                             "(R = 6,371,008.8 m); WGS84 ellipsoid figure alongside")
        ok = abs(rel) <= P12_TOLERANCE and abs(ell - span) / span <= P12_TOLERANCE
        ev_ = [ev(pts[0][3], note="first marker"), ev(pts[-1][3], note="last marker")]
        title_core = (f"{sph:,.0f} m from {len(pts)} marker coordinates vs {span:,.0f} m chainage span "
                      f"({abs(rel) * 100:.3f}%)")
        if ok:
            out.append(Observation(
                check_id="P-12", family="technical", status=PASS,
                title=f"Alignment length: {title_core} — {labels.get(doc_id, doc_id)}",
                summary=(f"Marker-to-marker steps scatter by up to ±{detail['step_max_abs_dev_m']} m (RMS "
                         f"{detail['step_rms_dev_m']} m) — block insertion points beside the centreline — but sum to "
                         f"{detail['step_dev_sum_m']:+} m over the whole length. On the WGS84 ellipsoid the length is "
                         f"{ell:,.0f} m ({(ell - span) / span * 100:+.3f}%). Both within {P12_TOLERANCE:.1%}."),
                method="tolerance", datum="DESIGN", key=f"p12:{labels.get(doc_id, doc_id)}", detail=detail,
                evidence=ev_))
        else:
            out.append(Observation(
                check_id="P-12", family="technical", status=FINDING,
                title=f"Alignment length differs from the chainage span: {title_core} — {labels.get(doc_id, doc_id)}",
                summary=f"Beyond {P12_TOLERANCE:.1%}; WGS84 length {ell:,.0f} m.",
                impact=P.DOCUMENTATION, base_priority=P.MINOR, method="tolerance", datum="DESIGN",
                cites_chainage=True, key=f"p12:{labels.get(doc_id, doc_id)}", detail=detail, evidence=ev_))
    return out


def run(con, case_id: str) -> list[Observation]:
    return p09(con, case_id) + p10(con, case_id) + p11(con, case_id) + p12(con, case_id)
