"""Checks on the drawing harvest.

P-06  Drawing vs drawing: every HIP block drawn in two drawing sets is compared field by
      field (R, Lc, Ls1, Ls2, V, e, Δ, N, E). Phase 0: 97 shared, zero differences.
      A HIP drawn on two overlapping sheets of one set is also compared with itself.
P-05  Drawing vs Curve Report: each distinct HIP is matched to a Curve Report PI station
      within 3 m and R and V compared. Phase 0: 72 of 72 exact. HIPs with no PI within
      3 m are listed, not compared — for spiral-curve-spiral elements the Curve Report
      gives the PI of the circular arc, which is not the HIP of the whole element.
I-13  Overlapping profile sheets: a station printed on two sheets must carry the same
      levels on both.

Numbers are compared as printed, allowing only for precision (55.000 = 55.00).
"""
from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations

from app.drawings.hip import COMPARED, same_value
from app.drawings.profile_band import BAND_LABEL, BANDS
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.validate.data import doc_labels

PI_TOL_M = 3.0
CH_DEC_RE = re.compile(r"(\d{1,3})\s*\+\s*(\d{1,3}(?:\.\d+)?)")
NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
LABEL = {"radius_m": "R", "lc_m": "Lc", "ls1_m": "Ls1", "ls2_m": "Ls2", "design_speed_kmph": "V",
         "superelevation_pct": "e%", "deflection": "Δ", "northing": "N", "easting": "E"}


def ch_dec(v) -> float | None:
    m = CH_DEC_RE.search(str(v or ""))
    return None if not m else int(m.group(1)) * 1000 + float(m.group(2))


def num(v) -> str | None:
    m = NUM_RE.search(str(v or "").replace(",", ""))
    return m.group(0) if m else None


def _records(con, case_id: str, entity_type: str, labels: dict) -> dict[str, dict[str, dict[str, list[dict]]]]:
    """doc_id → record_id → attribute → assertions, first page first."""
    out: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type=? ORDER BY doc_id, record_id,"
                         " page_no, row_no", (case_id, entity_type)):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        out[a["doc_id"]][a["record_id"]][a["attribute"]].append(a)
    return out


def _hips(con, case_id: str, labels: dict) -> dict[str, dict[str, dict[str, list[dict]]]]:
    """doc_id → station_raw → attribute → assertions (first sheet first)."""
    out: dict = {}
    for doc_id, recs in _records(con, case_id, "HIP", labels).items():
        out[doc_id] = {r["hip_station"][0]["value_raw"]: r for r in recs.values() if r.get("hip_station")}
    return out


def _v(hip: dict[str, list[dict]], attr: str) -> str | None:
    a = hip.get(attr)
    return a[0]["value_norm"] if a else None


def hip_vs_hip(con, case_id: str, labels: dict, hips: dict) -> list[Observation]:
    out = []
    # within one set: the same HIP on two overlapping sheets
    for doc_id, by in hips.items():
        repeated, diffs = 0, []
        for st, h in by.items():
            if len({a["page_no"] for a in h["hip_station"]}) < 2:
                continue
            repeated += 1
            for attr in COMPARED:
                vals = h.get(attr, [])
                for other in vals[1:]:
                    if not same_value(vals[0]["value_norm"], other["value_norm"]):
                        diffs.append((st, attr, vals[0], other))
        if repeated and diffs:
            out.append(Observation(
                check_id="P-06", family="internal", status=FINDING,
                title=f"{labels[doc_id]}: {len(diffs)} HIP values differ between sheets showing the same HIP",
                summary="; ".join(f"HIP {st} {LABEL[a]}: p{x['page_no']} {x['value_raw']} vs p{y['page_no']} "
                                  f"{y['value_raw']}" for st, a, x, y in diffs[:6]),
                impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True,
                key=f"self:{doc_id}",
                detail=dict(differences=[dict(hip=st, field=LABEL[a], page=x["page_no"], value=x["value_raw"],
                                              other_page=y["page_no"], other_value=y["value_raw"])
                                         for st, a, x, y in diffs]),
                evidence=[e for _, _, x, y in diffs[:10] for e in (ev(x), ev(y))]))
        elif repeated:
            out.append(Observation(
                check_id="P-06", family="internal", status=PASS,
                title=f"{labels[doc_id]}: {repeated} HIP blocks drawn on two sheets agree with themselves",
                summary=f"Every field of every repeated HIP block is identical on both sheets ({len(by)} distinct HIPs).",
                datum="DESIGN", key=f"self:{doc_id}", detail=dict(repeated=repeated, distinct=len(by))))
    # across sets
    for da, db in combinations(sorted(hips, key=lambda d: labels[d]), 2):
        A, B = hips[da], hips[db]
        shared = sorted(set(A) & set(B), key=ch_dec)
        if not shared:
            continue
        la, lb = labels[da], labels[db]
        tally = {a: [0, 0] for a in COMPARED}
        diffs = []
        for st in shared:
            for attr in COMPARED:
                x, y = A[st].get(attr), B[st].get(attr)
                if not x or not y:
                    continue
                if same_value(x[0]["value_norm"], y[0]["value_norm"]):
                    tally[attr][0] += 1
                else:
                    tally[attr][1] += 1
                    diffs.append((st, attr, x[0], y[0]))
        only_a = sorted(set(A) - set(B), key=ch_dec)
        only_b = sorted(set(B) - set(A), key=ch_dec)
        rows = [dict(field=LABEL[a], agree=v[0], differ=v[1]) for a, v in tally.items() if sum(v)]
        one_side = [dict(hip=s, drawn_in=la) for s in only_a] + [dict(hip=s, drawn_in=lb) for s in only_b]
        common = dict(datum="DESIGN", key=f"{da}:{db}", method="exact")
        if not diffs:
            out.append(Observation(
                check_id="P-06", family="reconciliation", status=PASS,
                title=f"{la} and {lb} agree on {len(shared)} of {len(shared)} shared HIP blocks",
                summary=(f"{len(A)} HIPs on the {la}, {len(B)} on the {lb}, {len(shared)} drawn in both; zero "
                         f"differences in radius, transition lengths, design speed, superelevation, deflection "
                         f"and coordinates."
                         + (f" Drawn in one set only: {', '.join(s['hip'] for s in one_side)}." if one_side else "")),
                detail=dict(shared=len(shared), fields=rows, one_set_only=one_side),
                evidence=[ev(A[shared[0]]["radius_m"][0]), ev(B[shared[0]]["radius_m"][0])], **common))
        else:
            out.append(Observation(
                check_id="P-06", family="reconciliation", status=FINDING,
                title=f"{la} and {lb}: {len(diffs)} HIP values differ across {len(shared)} shared HIP blocks",
                summary="; ".join(f"HIP {st} {LABEL[a]} {x['value_raw']} vs {y['value_raw']}"
                                  for st, a, x, y in diffs[:6]),
                impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, cites_chainage=True,
                detail=dict(shared=len(shared), fields=rows, one_set_only=one_side,
                            differences=[dict(hip=st, field=LABEL[a], a=x["value_raw"], b=y["value_raw"])
                                         for st, a, x, y in diffs]),
                evidence=[e for _, _, x, y in diffs[:10] for e in (ev(x), ev(y))], **common))
    return out


def hip_vs_curve_report(con, case_id: str, labels: dict, hips: dict) -> list[Observation]:
    curves = []
    for doc_id, recs in _records(con, case_id, "HORIZONTAL_CURVE", labels).items():
        for r in recs.values():
            pi = ch_dec(r["pi_station"][0]["value_raw"]) if r.get("pi_station") else None
            if pi is not None and r.get("radius"):
                curves.append((pi, r))
    if not hips:
        return []
    if not curves:
        return [Observation(check_id="P-05", family="reconciliation", status=UNEVALUABLE,
                            title="HIP blocks not compared with the Curve Report: no Curve Report loaded",
                            summary="Load the Curve Report workbook (sheet 'HCR Data') to compare R and V.",
                            key="no-curve-report")]
    # one HIP per station: the first drawing set that shows it is the evidence
    union: dict[str, dict] = {}
    for doc_id in sorted(hips, key=lambda d: labels[d]):
        for st, h in hips[doc_id].items():
            union.setdefault(st, h)
    matched, unmatched, diffs = [], [], []
    for st in sorted(union, key=ch_dec):
        h = union[st]
        s = ch_dec(st)
        d, c = min(((abs(pi - s), r) for pi, r in curves), key=lambda t: t[0])
        if d > PI_TOL_M:
            unmatched.append(dict(hip=st, nearest_pi_m=round(d, 2), drawn_R=_v(h, "radius_m"),
                                  drawn_V=_v(h, "design_speed_kmph")))
            continue
        cr, cv = num(c["radius"][0]["value_raw"]), num(c["design_speed"][0]["value_raw"]) if c.get("design_speed") else None
        hr, hv = _v(h, "radius_m"), _v(h, "design_speed_kmph")
        ok_r, ok_v = same_value(hr, cr), cv is not None and same_value(hv, cv)
        row = dict(hip=st, pi=c["pi_station"][0]["value_raw"], offset_m=round(d, 2), drawn_R=hr, report_R=cr,
                   drawn_V=hv, report_V=cv, agree="yes" if ok_r and ok_v else "NO")
        matched.append(row)
        if not (ok_r and ok_v):
            diffs.append((row, h, c))
    doc = next(iter({labels[r[1]["pi_station"][0]["doc_id"]] for r in curves}))
    spiral = sum(1 for u in unmatched if _v(union[u["hip"]], "ls1_m") not in (None, "NR"))
    note = f"have no Curve Report PI within {PI_TOL_M:g} m and are not compared"
    if unmatched and spiral == len(unmatched):
        note += (f"; all {spiral} carry transition spirals, and for a spiral-curve-spiral element the report "
                 f"states the PI of the circular arc, not of the whole element")
    common = dict(datum="DESIGN", key="hip-vs-hcr", method="tolerance")
    if not diffs:
        return [Observation(
            check_id="P-05", family="reconciliation", status=PASS,
            title=f"Drawings and {doc} agree on R and V at {len(matched)} of {len(matched)} matched HIPs",
            summary=(f"{len(union)} distinct HIPs on the drawings; {len(matched)} have a Curve Report PI within "
                     f"{PI_TOL_M:g} m and every radius and design speed is identical. {len(unmatched)} HIPs {note}."),
            detail=dict(matched=matched, unmatched=unmatched),
            evidence=[ev(union[matched[0]["hip"]]["radius_m"][0])] if matched else [], **common)]
    return [Observation(
        check_id="P-05", family="reconciliation", status=FINDING,
        title=f"Drawings and {doc}: R or V differ at {len(diffs)} of {len(matched)} matched HIPs",
        summary="; ".join(f"HIP {r['hip']}: R {r['drawn_R']} vs {r['report_R']}, V {r['drawn_V']} vs {r['report_V']}"
                          for r, _, _ in diffs[:6]),
        impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, cites_chainage=True,
        detail=dict(matched=matched, unmatched=unmatched),
        evidence=[e for _, h, c in diffs[:10] for e in (ev(h["radius_m"][0]), ev(c["radius"][0]))], **common)]


def profile_repeats(con, case_id: str, labels: dict) -> list[Observation]:
    out = []
    for doc_id, recs in _records(con, case_id, "PROFILE_STATION", labels).items():
        repeated, diffs = 0, []
        for r in recs.values():
            if len(r.get("design_chainage", [])) < 2:
                continue
            repeated += 1
            for band in BANDS:
                vals = r.get(band, [])
                for other in vals[1:]:
                    if vals[0]["value_norm"] != other["value_norm"]:
                        diffs.append((r["design_chainage"][0]["value_raw"], band, vals[0], other))
        if not repeated:
            continue
        label = labels[doc_id]
        if not diffs:
            out.append(Observation(
                check_id="I-13", family="internal", status=PASS,
                title=f"{label}: {repeated} stations printed on two sheets carry identical levels",
                summary="Every level of every station repeated on overlapping profile sheets is the same on both.",
                datum="DESIGN", key=doc_id, detail=dict(repeated=repeated)))
            continue
        pairs = sorted({(x["page_no"], y["page_no"]) for _, _, x, y in diffs})
        bands = sorted({BAND_LABEL[b] for _, b, _, _ in diffs})
        out.append(Observation(
            check_id="I-13", family="internal", status=FINDING,
            title=(f"{label}: {len(diffs)} level readings differ between overlapping sheets "
                   f"({', '.join(f'p{a}/p{b}' for a, b in pairs)})"),
            summary=(f"{repeated} stations are printed on two sheets; {len(diffs)} readings of "
                     f"{', '.join(bands)} differ between them. First: "
                     + "; ".join(f"{ch} {BAND_LABEL[b]} p{x['page_no']} {x['value_raw']} vs p{y['page_no']} "
                                 f"{y['value_raw']}" for ch, b, x, y in diffs[:3])),
            impact=P.QUANTITY, base_priority=P.MINOR, datum="DESIGN", cites_chainage=True, key=doc_id,
            detail=dict(repeated=repeated,
                        differences=[dict(chainage=ch, band=BAND_LABEL[b], page=x["page_no"], value=x["value_raw"],
                                          other_page=y["page_no"], other_value=y["value_raw"])
                                     for ch, b, x, y in diffs]),
            evidence=[e for _, _, x, y in diffs[:10] for e in (ev(x), ev(y))]))
    return out


def run(con, case_id: str) -> list[Observation]:
    labels = doc_labels(con, case_id)
    hips = _hips(con, case_id, labels)
    return hip_vs_hip(con, case_id, labels, hips) + hip_vs_curve_report(con, case_id, labels, hips) \
        + profile_repeats(con, case_id, labels)
