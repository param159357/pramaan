"""Checks on the drawing harvest.

P-06  Drawing vs drawing: every HIP block drawn in two drawing sets is compared field by
      field (R, Lc, Ls1, Ls2, V, e, Δ, N, E). Phase 0: 97 shared, zero differences.
      A HIP drawn on two overlapping sheets of one set is also compared with itself.
P-05  Drawing vs Curve Report: each distinct HIP is matched to a Curve Report PI station
      within 3 m and R and V compared. Phase 0: 72 of 72 exact. HIPs with no PI within
      3 m are listed, not compared — for spiral-curve-spiral elements the Curve Report
      gives the PI of the circular arc, which is not the HIP of the whole element.
I-13  Overlapping profile sheets: a station printed on two sheets must carry the same
      levels on both. Only bands that pass the I-17 guard are compared.
I-17  A profile band that repeats another band on the same sheet. Every value of one band
      equal to another band's at every station (≥ 10 stations) means the band does not carry
      its own quantity — on Plan & Profile p6 and p7 the two 'EGL AT 15 M FROM CL' bands print
      the 'PRO. FRL AT RHS' values, 56 of 56. The reader reads the three columns from three
      different x positions, so this is what the sheet prints, not a column read twice. Such a
      band is reported here and is never compared with another sheet (I-13) — a difference
      against a band that is a copy of the FRL is not a difference in ground levels.

Numbers are compared as printed, allowing only for precision (55.000 = 55.00).
"""
from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations

from app.drawings.hip import COMPARED, same_value
from app.drawings.profile_band import BAND_LABEL, BANDS
from app.model.normalise import CH_DEC, NUM, ch_decimal, first_number_text
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.validate.data import curve_report_gap, doc_labels

PI_TOL_M = 3.0
CH_DEC_RE = re.compile(CH_DEC)
NUM_RE = re.compile(NUM)
LABEL = {"radius_m": "R", "lc_m": "Lc", "ls1_m": "Ls1", "ls2_m": "Ls2", "design_speed_kmph": "V",
         "superelevation_pct": "e%", "deflection": "Δ", "northing": "N", "easting": "E"}


def ch_dec(v) -> float | None:
    m = CH_DEC_RE.search(str(v or ""))
    return None if not m else ch_decimal(m.group(1), m.group(2))


def num(v) -> str | None:
    return first_number_text(v)


def _records(con, case_id: str, entity_type: str, labels: dict) -> dict[str, dict[str, dict[str, list[dict]]]]:
    """doc_id → record_id → attribute → assertions, first page first."""
    out: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type=?"
                         " ORDER BY (SELECT filename FROM documents d WHERE d.doc_id=assertions.doc_id), record_id,"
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
        if not diffs and not rows:
            out.append(Observation(
                check_id="P-06", family="reconciliation", status=UNEVALUABLE,
                title=f"{la} and {lb} not compared: no HIP field was read on both sets",
                summary=f"{len(shared)} HIP(s) drawn in both, but none carries a field read on each side.", **common))
            continue
        if not diffs:
            ref = next((s for s in shared if A[s].get("radius_m") and B[s].get("radius_m")), None)
            out.append(Observation(
                check_id="P-06", family="reconciliation", status=PASS,
                title=f"{la} and {lb} agree on {len(shared)} of {len(shared)} shared HIP blocks",
                summary=(f"{len(A)} HIPs on the {la}, {len(B)} on the {lb}, {len(shared)} drawn in both; zero "
                         f"differences in radius, transition lengths, design speed, superelevation, deflection "
                         f"and coordinates."
                         + (f" Drawn in one set only: {', '.join(s['hip'] for s in one_side)}." if one_side else "")),
                detail=dict(shared=len(shared), fields=rows, one_set_only=one_side),
                evidence=[ev(A[ref]["radius_m"][0]), ev(B[ref]["radius_m"][0])] if ref else [], **common))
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
        gap = curve_report_gap(con, case_id) or "no curve with a PI station and radius was read"
        return [Observation(check_id="P-05", family="reconciliation", status=UNEVALUABLE,
                            title=f"HIP blocks not compared with the Curve Report: {gap}",
                            summary="R and V on the drawings need the Curve Report's 'HCR Data' curves to compare with.",
                            key="no-curve-report")]
    # one HIP per station: the first drawing set that shows it is the evidence
    union: dict[str, dict] = {}
    for doc_id in sorted(hips, key=lambda d: labels[d]):
        for st, h in hips[doc_id].items():
            union.setdefault(st, h)
    matched, unmatched, diffs, not_read = [], [], [], []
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
        if None in (hr, hv, cr, cv):
            # a value not read on one side is not a difference: the HIP is not compared
            not_read.append(dict(hip=st, pi=c["pi_station"][0]["value_raw"], drawn_R=hr, drawn_V=hv,
                                 report_R=cr, report_V=cv))
            continue
        ok_r, ok_v = same_value(hr, cr), same_value(hv, cv)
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
    if not matched:
        return [Observation(
            check_id="P-05", family="reconciliation", status=UNEVALUABLE,
            title=f"Drawings and {doc} not compared: no HIP on the drawings could be compared with a Curve Report PI",
            summary=f"{len(unmatched)} HIP block(s) {note}."
                    + (f" {len(not_read)} near a PI lack R or V on one side." if not_read else ""), **common)]
    if not diffs:
        return [Observation(
            check_id="P-05", family="reconciliation", status=PASS,
            title=f"Drawings and {doc} agree on R and V at {len(matched)} of {len(matched)} matched HIPs",
            summary=(f"{len(union)} distinct HIPs on the drawings; {len(matched)} have a Curve Report PI within "
                     f"{PI_TOL_M:g} m and every radius and design speed is identical. {len(unmatched)} HIPs {note}."
                     + (f" {len(not_read)} HIPs near a Curve Report PI lack R or V on one side and are not compared."
                        if not_read else "")),
            detail=dict(matched=matched, unmatched=unmatched, **(dict(not_read=not_read) if not_read else {})),
            evidence=[ev(union[matched[0]["hip"]]["radius_m"][0])] if matched else [], **common)]
    return [Observation(
        check_id="P-05", family="reconciliation", status=FINDING,
        title=f"Drawings and {doc}: R or V differ at {len(diffs)} of {len(matched)} matched HIPs",
        summary="; ".join(f"HIP {r['hip']}: R {r['drawn_R']} vs {r['report_R']}, V {r['drawn_V']} vs {r['report_V']}"
                          for r, _, _ in diffs[:6]),
        impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, cites_chainage=True,
        detail=dict(matched=matched, unmatched=unmatched),
        evidence=[e for _, h, c in diffs[:10] for e in (ev(h["radius_m"][0]), ev(c["radius"][0]))
                  if h.get("radius_m")], **common)]


MIN_DUP_STATIONS = 10


def duplicate_bands(con, case_id: str) -> dict[tuple[str, int], dict[str, tuple[str, int]]]:
    """(doc_id, page) → {band: (band it repeats, stations)} for non-FRL bands that equal another
    band at every station of the sheet."""
    cols: dict[tuple[str, int], dict[str, dict[int, str]]] = defaultdict(lambda: defaultdict(dict))
    for a in con.execute("SELECT doc_id, page_no, attribute, ch_from_m, value_norm FROM assertions"
                         " WHERE case_id=? AND entity_type='PROFILE_STATION' AND attribute IN (%s)"
                         % ",".join("?" * len(BANDS)), (case_id, *BANDS)):
        cols[(a["doc_id"], a["page_no"])][a["attribute"]][a["ch_from_m"]] = a["value_norm"]
    out: dict[tuple[str, int], dict[str, tuple[str, int]]] = {}
    for key, bands in cols.items():
        for x, y in combinations(sorted(bands), 2):
            common = [c for c in bands[x] if c in bands[y]]
            if len(common) < MIN_DUP_STATIONS or any(bands[x][c] != bands[y][c] for c in common):
                continue
            for b, other in ((x, y), (y, x)):
                if b.startswith("frl"):               # an FRL is the band others may copy, not the copy
                    continue
                have = out.setdefault(key, {}).get(b)
                # name the FRL as what the band repeats when it repeats one
                if have is None or (other.startswith("frl") and not have[0].startswith("frl")):
                    out[key][b] = (other, len(common))
    return out


def band_duplicates(con, case_id: str, labels: dict, dups: dict) -> list[Observation]:
    by_doc: dict[str, list] = defaultdict(list)
    for (doc_id, page), bands in sorted(dups.items(), key=lambda kv: (labels.get(kv[0][0], ""), kv[0][1])):
        by_doc[doc_id].append((page, bands))
    out = []
    for doc_id, pages in by_doc.items():
        label = labels.get(doc_id, doc_id)
        parts = []
        for page, bands in pages:
            # name each copied band once, against an FRL where it repeats one
            parts.append(f"p{page}: " + ", ".join(
                f"{BAND_LABEL[b]} = {BAND_LABEL[bands[b][0]]} ({bands[b][1]}/{bands[b][1]})" for b in sorted(bands)))
        ev_rows = [dict(r) for r in con.execute(
            "SELECT * FROM assertions WHERE case_id=? AND doc_id=? AND entity_type='PROFILE_STATION' AND page_no=?"
            " AND attribute IN (%s) ORDER BY ch_from_m LIMIT 4" % ",".join("?" * len(BANDS)),
            (case_id, doc_id, pages[0][0], *BANDS))]
        for r in ev_rows:
            r["doc"] = label
        out.append(Observation(
            check_id="I-17", family="internal", status=FINDING,
            title=f"{label}: profile bands that repeat another band at every station — " + "; ".join(parts),
            summary=("On these sheets the named bands print exactly the values of another band at every station. "
                     "The three columns are read from three different x positions on the sheet, so this is the "
                     "drawing's content, not a column read twice: the existing-ground bands carry the finished road "
                     "level. These bands are not compared with other sheets (I-13). Verify on the sheet: the first "
                     "station's values are cited."),
            impact=P.QUANTITY, base_priority=P.MINOR, datum="DESIGN", cites_chainage=True, key=f"dup:{doc_id}",
            detail=dict(pages=[dict(page=pg, bands={BAND_LABEL[b]: dict(repeats=BAND_LABEL[o], stations=n)
                                                    for b, (o, n) in bands.items()}) for pg, bands in pages]),
            evidence=[ev(r, note=BAND_LABEL.get(r["attribute"], r["attribute"])) for r in ev_rows]))
    return out


def profile_repeats(con, case_id: str, labels: dict, dups: dict | None = None) -> list[Observation]:
    out = []
    dups = dups or {}
    for doc_id, recs in _records(con, case_id, "PROFILE_STATION", labels).items():
        repeated, diffs = 0, []
        for r in recs.values():
            if len(r.get("design_chainage", [])) < 2:
                continue
            repeated += 1
            for band in BANDS:
                vals = [v for v in r.get(band, []) if band not in dups.get((doc_id, v["page_no"]), {})]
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

        def _d(x, y):
            try:
                return float(y["value_norm"]) - float(x["value_norm"])
            except (TypeError, ValueError):
                return None
        deltas = [abs(d) for d in (_d(x, y) for _, _, x, y in diffs) if d is not None]
        by_pair = []
        for a, b in pairs:
            chs = sorted({ch for ch, _, x, y in diffs if (x["page_no"], y["page_no"]) == (a, b)})
            dd = [abs(_d(x, y)) for ch, _, x, y in diffs if (x["page_no"], y["page_no"]) == (a, b)
                  and _d(x, y) is not None]
            by_pair.append((a, b, chs, min(dd) if dd else None, max(dd) if dd else None))
        n_ch = len({ch for ch, _, _, _ in diffs})
        span = "; ".join(f"p{a}/p{b} {chs[0]}–{chs[-1]} ({len(chs)} ch)" if len(chs) > 1 else f"p{a}/p{b} {chs[0]}"
                         for a, b, chs, _, _ in by_pair)
        out.append(Observation(
            check_id="I-13", family="internal", status=FINDING,
            title=(f"{label}: {', '.join(bands)} differ by {min(deltas):.2f}–{max(deltas):.2f} m at {n_ch} chainages "
                   f"printed on two sheets — {span}" if deltas else
                   f"{label}: {len(diffs)} level readings differ between overlapping sheets — {span}"),
            summary=(f"{repeated} stations are printed on two sheets; {len(diffs)} readings ({', '.join(bands)}) at "
                     f"{n_ch} chainages differ. "
                     + " ".join(f"Sheets p{a}/p{b}: {', '.join(chs)} — {lo:.2f} to {hi:.2f} m."
                                for a, b, chs, lo, hi in by_pair if lo is not None)
                     + " Each: " + "; ".join(f"{ch} {BAND_LABEL[b]} p{x['page_no']} {x['value_raw']} vs "
                                             f"p{y['page_no']} {y['value_raw']}" for ch, b, x, y in diffs[:24])),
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
    dups = duplicate_bands(con, case_id)
    return hip_vs_hip(con, case_id, labels, hips) + hip_vs_curve_report(con, case_id, labels, hips) \
        + band_duplicates(con, case_id, labels, dups) + profile_repeats(con, case_id, labels, dups)
