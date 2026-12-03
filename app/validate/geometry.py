"""Geometric checks: the rule library applied to the Curve Report and the drawings.

P-01   Profile re-derived from the Curve Report PVIs vs the FRL printed on the drawings (DEMO 1)
P-02   Horizontal curve R ≥ R_min                    P-03  Vertical curve K ≥ K_min
P-04   Grade continuity between PVIs                 P-14  Gradient ≤ limiting gradient
RL-01  Rule library self-validation against the consultant's stated minimums
R-12   Identical radius and design speed, different superelevation on the drawings (DEMO 3)
P-17   Superelevation on the drawings ≤ the IRC:SP:84 maximum, curve by curve (no peer needed)
T-04   The project's minimum-radius curves among those receiving the lower superelevation
"""
from __future__ import annotations

import re
import statistics
from collections import defaultdict

from app.model.normalise import NUM, first_number
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.rules import geometric as G
from app.rules import irc
from app.validate.data import curve_report_gap, doc_labels
from app.validate.drawings import _hips, ch_dec

RESIDUAL_LIMIT_MM = 5.0      # FRL is printed to the millimetre; 5 mm allows rounding at both ends
GRADE_TOL = 5e-5             # grades are printed to 5 decimals, elevations to the millimetre
NUM_RE = re.compile(NUM)
STATED_K = {"SSD": "minimum_k_for_stopping_sight_distance",
            # the report's 'passing' column holds the intermediate sight distance K (135 at 100 km/h)
            "ISD": "minimum_k_for_passing_sight_distance",
            "HSD": "minimum_k_for_headlight_sight_distance"}


def _num(v) -> float | None:
    return first_number(v)


def _fmt_ch(m: float) -> str:
    return f"{int(m // 1000)}+{m % 1000:06.2f}" if m % 1 else f"{int(m // 1000)}+{int(m % 1000):03d}"


def _entities(con, case_id: str, entity_type: str, labels: dict) -> dict[str, dict[str, dict]]:
    """entity_key → attribute → first assertion (lowest table / row)."""
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type=? ORDER BY entity_key, sheet,"
                         " page_no, row_no", (case_id, entity_type)):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        out[a["entity_key"]].setdefault(a["attribute"], a)
    return out


def load_pvis(con, case_id: str, labels: dict) -> list[G.PVI]:
    pvis = []
    for key, at in _entities(con, case_id, "PVI", labels).items():
        st = ch_dec(at["pvi_station"]["value_raw"]) if "pvi_station" in at else None
        z = _num(at["pvi_elevation"]["value_raw"]) if "pvi_elevation" in at else None
        if st is None or z is None:
            continue
        g = lambda k: _num(at[k]["value_raw"]) if k in at else None     # noqa: E731
        length = g("profile_curve_length") or g("profile_curve_length_m") or 0.0
        if length and (g("grade_in") is None or g("grade_out") is None):
            continue                    # a vertical curve needs both grades; the end PVIs (no curve) carry one
        typ = at["profile_curve_type"]["value_raw"] if "profile_curve_type" in at else None
        stated = {s: _num(at[c]["value_raw"]) for s, c in STATED_K.items() if c in at}
        pvis.append(G.PVI(st, z, g("grade_in"), g("grade_out"), typ, length, g("k_value"),
                          int(g("design_speed")) if g("design_speed") else None,
                          at["sight_distance_followed"]["value_raw"] if "sight_distance_followed" in at else None,
                          stated, ref=at))
    return sorted(pvis, key=lambda v: v.station)


def drawn_frl(con, case_id: str, labels: dict) -> tuple[list[tuple[int, float]], dict[int, dict]]:
    """Main-line FRL ('PRO. FRL') at each profile station, first sheet's reading."""
    vals: dict[int, float] = {}
    refs: dict[int, dict] = {}
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_type='PROFILE_STATION' AND"
                         " attribute='frl_m' ORDER BY ch_from_m, page_no", (case_id,)):
        if a["ch_from_m"] in vals or _num(a["value_norm"]) is None:
            continue
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        vals[a["ch_from_m"]] = _num(a["value_norm"])
        refs[a["ch_from_m"]] = a
    return sorted(vals.items()), refs


def profile_rederivation(con, case_id: str, labels: dict, pvis: list[G.PVI]) -> list[Observation]:
    drawn, refs = drawn_frl(con, case_id, labels)
    if not drawn:
        return []
    if len(pvis) < 2:
        return [Observation(check_id="P-01", family="technical", status=UNEVALUABLE,
                            title="Profile not re-derived: no vertical curve report loaded",
                            summary="Load the Curve Report (sheets 'VCR' / 'VCR DATA') to rebuild the profile.",
                            key="no-vcr")]
    res = G.rederive(pvis, drawn)
    ab = [abs(r.mm) for r in res]
    over = [r for r in res if abs(r.mm) > RESIDUAL_LIMIT_MM]
    worst = sorted(res, key=lambda r: -abs(r.mm))[:10]
    lo, hi = res[0].chainage, res[-1].chainage
    km = (hi - lo) / 1000
    n_curves = sum(1 for v in pvis if v.curve_type)
    detail = dict(stations=len(res), extent=f"{_fmt_ch(lo)} → {_fmt_ch(hi)}", pvis=len(pvis),
                  mean_abs_mm=round(statistics.mean(ab), 2), max_abs_mm=round(max(ab), 2),
                  over_5mm=len(over), within_1mm=sum(a <= 1.0 for a in ab),
                  not_compared=len(drawn) - len(res),
                  worst=[dict(chainage=_fmt_ch(r.chainage), drawn=f"{r.drawn:.3f}", computed=f"{r.computed:.4f}",
                              residual_mm=round(r.mm, 2)) for r in worst],
                  chart=f"/cases/{case_id}/profile")
    w = worst[0]
    near = min(pvis, key=lambda v: abs(v.station - w.chainage))
    evidence = [ev(refs[w.chainage], note=f"largest residual {w.mm:+.1f} mm"),
                ev(near.ref["pvi_elevation"], note="nearest PVI")]
    common = dict(datum="DESIGN", key="vcr-vs-drawings", method="tolerance", detail=detail, evidence=evidence)
    if not over:
        return [Observation(
            check_id="P-01", family="technical", status=PASS,
            title=(f"Profile re-derived from {len(pvis)} PVIs matches the drawn FRL at {len(res):,} stations: "
                   f"max {max(ab):.1f} mm"),
            summary=(f"The finished road level was recomputed at every drawn station across {km:.0f} km from the "
                     f"Curve Report's grades and {n_curves} parabolic vertical curves alone, and compared with the "
                     f"FRL printed on the Plan & Profile sheets. Mean absolute difference {statistics.mean(ab):.1f} mm, "
                     f"maximum {max(ab):.1f} mm, none above {RESIDUAL_LIMIT_MM:g} mm."),
            **common)]
    return [Observation(
        check_id="P-01", family="technical", status=FINDING,
        title=f"Drawn FRL departs from the Curve Report profile by more than {RESIDUAL_LIMIT_MM:g} mm at {len(over)} stations",
        summary="; ".join(f"{_fmt_ch(r.chainage)}: drawn {r.drawn:.3f}, computed {r.computed:.3f} ({r.mm:+.0f} mm)"
                          for r in sorted(over, key=lambda r: -abs(r.mm))[:6]),
        impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, cites_chainage=True, **common)]


def vertical_rules(case_id: str, pvis: list[G.PVI]) -> tuple[list[Observation], list[dict]]:
    out = []
    ks = G.k_checks(pvis)
    if ks:
        bad = [r for r in ks if not r["ok"]]
        n_crest = sum(1 for r in ks if r["pvi"].curve_type == "Crest")
        n_sag = len(ks) - n_crest
        rows = [dict(pvi=_fmt_ch(r["pvi"].station), type=r["pvi"].curve_type, speed=r["pvi"].speed, sight=r["sight"],
                     K=r["pvi"].k, K_min=r["k_min"], margin=None if r["k_min"] is None else round(r["pvi"].k / r["k_min"], 2),
                     ok="yes" if r["ok"] else "NO") for r in ks]
        tight = sorted((x for x in rows if x["margin"]), key=lambda x: x["margin"])[:5]
        if not bad:
            out.append(Observation(
                check_id="P-03", family="technical", status=PASS,
                title=f"Vertical curves: K ≥ K_min on all {n_crest} crests and {n_sag} sags",
                summary=(f"Each curve's K checked against IRC:SP:23 for the sight distance the report says it followed. "
                         f"Tightest margin: {tight[0]['pvi']} K {tight[0]['K']} vs {tight[0]['K_min']}."),
                datum="DESIGN", key="k", detail=dict(tightest=tight, curves=rows)))
        else:
            out.append(Observation(
                check_id="P-03", family="technical", status=FINDING,
                title=f"Vertical curves: K below K_min at {len(bad)} of {len(ks)} curves",
                summary="; ".join(f"{_fmt_ch(r['pvi'].station)} {r['pvi'].curve_type} {r['sight']}: K {r['pvi'].k} < {r['k_min']}"
                                  for r in bad[:6]),
                impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True, key="k",
                detail=dict(curves=rows),
                evidence=[ev(r["pvi"].ref["k_value"]) for r in bad[:10] if "k_value" in r["pvi"].ref]))
    gc = G.grade_continuity(pvis, GRADE_TOL)
    if gc:
        breaks = [g for g in gc if not g["ok"]]
        dmax = max((g["deviation"] or 0) for g in gc)
        rows = [dict(frm=_fmt_ch(g["frm"]), to=_fmt_ch(g["to"]), grade=g["grade"], chord=g["chord"],
                     deviation=g["deviation"]) for g in breaks]
        if not breaks:
            out.append(Observation(
                check_id="P-04", family="internal", status=PASS,
                title=f"Grade continuity: {len(gc)} of {len(gc)} grades between PVIs, zero breaks",
                summary=(f"Each PVI's grade out equals the next PVI's grade in, and both equal the rise between their "
                         f"elevations over their spacing (largest deviation {dmax:.6f})."),
                datum="DESIGN", key="grades", detail=dict(intervals=len(gc), max_deviation=dmax)))
        else:
            out.append(Observation(
                check_id="P-04", family="internal", status=FINDING,
                title=f"Grade continuity: {len(breaks)} of {len(gc)} grades break between PVIs",
                summary="; ".join(f"{r['frm']}–{r['to']}: stated {r['grade']}, chord {r['chord']}" for r in rows[:6]),
                impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True, key="grades",
                detail=dict(breaks=rows),
                evidence=[ev(g["b"].ref["grade_in"]) for g in breaks[:10] if "grade_in" in g["b"].ref]))
        grades = [(g["frm"], g["to"], g["grade"]) for g in gc if g["grade"] is not None]
        steep = [g for g in grades if abs(g[2]) > irc.GRADE_LIMITING + 1e-9]
        ruling = [g for g in grades if irc.GRADE_RULING < abs(g[2]) <= irc.GRADE_LIMITING + 1e-9]
        rrows = [dict(frm=_fmt_ch(a), to=_fmt_ch(b), grade_pct=round(g * 100, 3)) for a, b, g in ruling]
        steepest = max(grades, key=lambda g: abs(g[2])) if grades else None
        if not grades:
            out.append(Observation(
                check_id="P-14", family="technical", status=UNEVALUABLE, datum="DESIGN", key="gradient",
                title="Gradients not checked against the limiting gradient: no grade between PVIs was read",
                summary=f"{len(gc)} PVI interval(s) found, none with a grade."))
        elif not steep:
            out.append(Observation(
                check_id="P-14", family="technical", status=PASS,
                title=f"Gradients: all {len(grades)} within the limiting gradient of 3.3 %",
                summary=(f"Steepest {abs(steepest[2]) * 100:.3f} % ({_fmt_ch(steepest[0])}–{_fmt_ch(steepest[1])}). "
                         f"{len(ruling)} grades exceed the ruling gradient of 2.5 % and stay within the limiting "
                         f"gradient. These limits are encoded from IRC:SP:73/84 and not checked against a stated "
                         f"value in the report."),
                datum="DESIGN", key="gradient", detail=dict(above_ruling=rrows)))
        else:
            out.append(Observation(
                check_id="P-14", family="technical", status=FINDING,
                title=f"Gradients: {len(steep)} grades exceed the limiting gradient of 3.3 %",
                summary="; ".join(f"{_fmt_ch(a)}–{_fmt_ch(b)} {g * 100:.2f} %" for a, b, g in steep[:6]),
                impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True, key="gradient",
                detail=dict(above_limiting=[dict(frm=_fmt_ch(a), to=_fmt_ch(b), grade_pct=round(g * 100, 3))
                                            for a, b, g in steep], above_ruling=rrows)))
    return out, ks


def horizontal_rules(con, case_id: str, labels: dict) -> tuple[list[Observation], list[dict]]:
    curves = []
    for key, at in _entities(con, case_id, "HORIZONTAL_CURVE", labels).items():
        r, v = (_num(at[k]["value_raw"]) if k in at else None for k in ("radius", "design_speed"))
        if r is None or v is None or "pi_station" not in at:
            continue
        curves.append(dict(pi=at["pi_station"]["value_raw"], radius=r, speed=int(v),
                           stated_min=_num(at["minimum_radius"]["value_raw"]) if "minimum_radius" in at else None,
                           ref=at))
    if not curves:
        gap = curve_report_gap(con, case_id)
        if gap and gap != "no Curve Report loaded":      # loaded but unread: say so, never drop P-02 silently
            return [Observation(check_id="P-02", family="technical", status=UNEVALUABLE,
                                title=f"Horizontal curves not checked against R_min: {gap}",
                                summary="P-02 needs each curve's radius and design speed from 'HCR Data'.",
                                key="r")], []
        return [], []
    rs = sorted(G.r_checks(curves), key=lambda c: ch_dec(c["pi"]))
    bad = [c for c in rs if not c["ok"]]
    tight = sorted(rs, key=lambda c: c["radius"] / (c["r_min"] or 1))[:5]
    rows = [dict(pi=c["pi"], speed=c["speed"], R=c["radius"], R_min=c["r_min"]) for c in tight]
    if not bad:
        return [Observation(
            check_id="P-02", family="technical", status=PASS,
            title=f"Horizontal curves: R ≥ R_min on {len(rs)} of {len(rs)} curves",
            summary=(f"Every Curve Report curve's radius is at or above the absolute minimum for its design speed "
                     f"(360 m at 100 km/h, 230 m at 80 km/h). {sum(c['radius'] == c['r_min'] for c in rs)} curves sit "
                     f"exactly at the minimum."),
            datum="DESIGN", key="r", detail=dict(tightest=rows))], rs
    return [Observation(
        check_id="P-02", family="technical", status=FINDING,
        title=f"Horizontal curves: R below R_min at {len(bad)} of {len(rs)} curves",
        summary="; ".join(f"{c['pi']}: R {c['radius']:g} < {c['r_min']:g} at {c['speed']} km/h" for c in bad[:6]),
        impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True, key="r",
        evidence=[ev(c["ref"]["radius"]) for c in bad[:10]])], rs


def rule_self_validation(ks: list[dict], rs: list[dict]) -> list[Observation]:
    nk, kdiff = G.self_validate_k(ks)
    nr, rdiff = G.self_validate_r(rs)
    if not nk and not nr:
        return []
    # A stated minimum that equals the rule's value at another design speed is the report
    # contradicting itself (its minimum belongs to a speed the curve is not designed for),
    # not the rule disagreeing with the report.
    by_value = {v: k for k, v in irc.R_MIN_ABS.items()}
    own = [r for r in rdiff if r["stated_min"] in by_value and by_value[r["stated_min"]] != r["speed"]]
    rdiff = [r for r in rdiff if r not in own]
    rows = [dict(rule="K_min (IRC:SP:23)", stated_by_report=nk, rule_agrees=nk - len(kdiff)),
            dict(rule="R_min (IRC:SP:73/84 plain & rolling)", stated_by_report=nr,
                 rule_agrees=nr - len(rdiff) - len(own),
                 report_states_another_speeds_minimum=len(own))]
    unstated = sorted({f"{r['pvi'].curve_type} {r['sight']}" for r in ks if r["stated"] is None})
    diffs = ([dict(rule="K_min", where=_fmt_ch(r["pvi"].station), report=r["stated"], rule_value=r["k_min"]) for r in kdiff]
             + [dict(rule="R_min", where=r["pi"], report=r["stated_min"], rule_value=r["r_min"]) for r in rdiff])
    note = (f" Curves with no stated minimum ({', '.join(unstated)}) are judged by the rule alone." if unstated else "")
    out = []
    if not diffs:
        agree_r = nr - len(own)
        r_part = (f"R_min {agree_r}/{agree_r}" + (f" ({len(own)} stated for another speed)" if own else "")
                  if nr else "R_min not checked (no Curve Report radius read)")
        k_part = f"K_min {nk}/{nk}" if nk else "K_min not checked (no vertical curve with a stated minimum K read)"
        out.append(Observation(
            check_id="RL-01", family="technical", status=PASS,
            title=f"Rule library agrees with the consultant's stated minimums: {k_part}, {r_part}",
            summary=("Before any curve is judged, each rule's minimum is compared with the minimum the Curve Report "
                     "states beside that curve. Every one agrees." + note
                     + (f" {len(own)} curve(s) state the minimum for a different design speed than their own; "
                        f"reported separately (I-14)." if own else "")),
            key="self", detail=dict(rules=rows)))
    else:
        out.append(Observation(
            check_id="RL-01", family="technical", status=FINDING,
            title=f"Rule library and the consultant's stated minimums differ at {len(diffs)} curves",
            summary="; ".join(f"{d['rule']} at {d['where']}: report {d['report']}, rule {d['rule_value']}" for d in diffs[:6]),
            impact=P.DOCUMENTATION, base_priority=P.MAJOR, key="self", detail=dict(rules=rows, differences=diffs)))
    if own:
        out.append(Observation(
            check_id="I-14", family="internal", status=FINDING,
            title=("Curve Report: " + "; ".join(
                f"curve at {r['pi']} designed at {r['speed']} km/h (R {r['radius']:g} m) states minimum "
                f"{r['stated_min']:g} m — the {by_value[r['stated_min']]} km/h minimum; the {r['speed']} km/h "
                f"minimum is {irc.R_MIN_ABS[r['speed']]:g} m" for r in own[:2])
                + (f" (+{len(own) - 2} more)" if len(own) > 2 else "")),
            summary="; ".join(
                f"{r['pi']}: designed at {r['speed']} km/h (R {r['radius']:g} m) but its stated minimum "
                f"{r['stated_min']:g} m is the {by_value[r['stated_min']]} km/h minimum" for r in own[:6])
                + ". The radius satisfies both, so the geometry is not in question; the design speed recorded "
                  "for the curve is.",
            impact=P.DOCUMENTATION, base_priority=P.MINOR, datum="DESIGN", cites_chainage=True, key="r-speed",
            detail=dict(curves=[dict(pi=r["pi"], speed=r["speed"], radius=r["radius"], stated_min=r["stated_min"],
                                     minimum_belongs_to=f"{by_value[r['stated_min']]} km/h") for r in own]),
            evidence=[e for r in own[:5] for e in (ev(r["ref"]["minimum_radius"]), ev(r["ref"]["design_speed"]))]))
    return out


def superelevation(con, case_id: str, labels: dict, rs: list[dict]) -> list[Observation]:
    hips = _hips(con, case_id, labels)
    if not hips:
        return []
    first_doc = sorted(hips, key=lambda d: labels[d])
    union: dict[str, dict] = {}
    for d in first_doc:
        for st, h in hips[d].items():
            union.setdefault(st, h)
    items = []
    for st, h in union.items():
        r = _num(h["radius_m"][0]["value_norm"]) if h.get("radius_m") else None
        v = _num(h["design_speed_kmph"][0]["value_norm"]) if h.get("design_speed_kmph") else None
        e = h["superelevation_pct"][0]["value_norm"] if h.get("superelevation_pct") else None
        if r and v and e:
            items.append(dict(station=ch_dec(st), label=st, radius=r, speed=int(v), e=e, ref=h))
    groups = G.e_peer_groups(items)
    bad = [g for g in groups if not g["consistent"] and all(e not in ("NC", "NR") for e in g["by_e"])]
    multi = [g for g in groups if len(g["members"]) > 1]
    sources = " and ".join(labels[d] for d in first_doc)
    # the project minimum radius per speed: the smallest radius the Curve Report designs to at that speed
    rmin_proj = {}
    for c in rs:
        rmin_proj[c["speed"]] = min(rmin_proj.get(c["speed"], 1e9), c["radius"])

    def fmt(e: str) -> str:
        return f"{float(e):.1f}%" if re.fullmatch(r"[\d.]+", e) else e

    rows = []
    for g in bad:
        by = sorted(g["by_e"].items(), key=lambda t: len(t[1]))
        minority, rest = by[0], by[1:]
        rows.append(dict(
            radius=f"{g['radius']:g} m", design_speed=f"{g['speed']} km/h",
            e_on_the_drawings=(f"{fmt(minority[0])} at {', '.join(m['label'] for m in minority[1])} — but "
                               + "; ".join(f"{fmt(e)} at {', '.join(m['label'] for m in ms)}" for e, ms in rest)),
            curves=len(g["members"]),
            # unknown, not "no", when the Curve Report's curves were not read
            project_minimum_radius=("yes" if rmin_proj.get(g["speed"]) == g["radius"] else "") if rmin_proj
            else "unknown (Curve Report curves not read)",
            v2_over_225R=f"{g['e_formula']:.1f}%"))
    out = []
    if not bad and not multi:
        return [Observation(
            check_id="R-12", family="reconciliation", status=UNEVALUABLE,
            title="Superelevation not compared: no two curves on the drawings share a radius and design speed",
            summary=f"{len(items)} HIP block(s) with radius, speed and superelevation were read; R-12 needs peers.",
            datum="DESIGN", key="e-peer")]
    if not bad:
        out.append(Observation(
            check_id="R-12", family="reconciliation", status=PASS,
            title=f"Superelevation consistent across {len(multi)} radius/speed groups on the drawings",
            summary="Every curve sharing a radius and design speed with another receives the same superelevation.",
            datum="DESIGN", key="e-peer"))
        return out
    ev_rows = []
    for g in bad:
        by = sorted(g["by_e"].items(), key=lambda t: len(t[1]))
        ev_rows += [ev(m["ref"]["superelevation_pct"][0], note=f"R {g['radius']:g} m, V {g['speed']}") for m in by[0][1]]
        ev_rows += [ev(by[-1][1][0]["ref"]["superelevation_pct"][0], note=f"peer, R {g['radius']:g} m")]
    out.append(Observation(
        check_id="R-12", family="reconciliation", status=FINDING,
        title=(f"Same radius and design speed, different superelevation: {len(bad)} radius/speed groups on the "
               f"drawings"),
        summary=(f"On the {sources}, curves of identical radius and design speed are given different "
                 f"superelevation at different chainages: "
                 + "; ".join(f"R {r['radius']} at {r['design_speed']}: {r['e_on_the_drawings']}" for r in rows[:2])
                 + ". Whether a design reason exists (built-up section, structure, junction) is not established; "
                   "this is a reconciliation request."),
        impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True, key="e-peer",
        detail=dict(groups=rows, consistent_groups=len(multi) - len(bad)), evidence=ev_rows))
    at_min = [g for g in bad if rmin_proj.get(g["speed"]) == g["radius"]]
    for g in at_min:
        by = sorted(g["by_e"].items(), key=lambda t: float(t[0]))
        low, high = by[0], by[-1]
        out.append(Observation(
            check_id="T-04", family="technical", status=FINDING,
            title=(f"R = {g['radius']:g} m, the project's minimum radius at {g['speed']} km/h, receives {fmt(low[0])} "
                   f"at {', '.join(m['label'] for m in low[1])} where identical curves receive {fmt(high[0])}"),
            summary=(f"{g['radius']:g} m is the smallest radius the Curve Report uses at {g['speed']} km/h and the "
                     f"absolute minimum for that speed: the curve with the least geometric margin. The lower "
                     f"superelevation goes to it at {', '.join(m['label'] for m in low[1])}, while "
                     f"{len(high[1])} identical curves receive {fmt(high[0])}. Reconciliation request: the design "
                     f"reason, if any, is not stated."),
            impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True,
            key=f"e-min:{g['radius']}:{g['speed']}",
            detail=dict(curves=[dict(hip=m["label"], e=fmt(e), radius=f"{g['radius']:g}", speed=g["speed"])
                                for e, ms in by for m in ms]),
            evidence=[ev(m["ref"]["superelevation_pct"][0]) for e, ms in by for m in ms][:10]))
    return out


def superelevation_max(con, case_id: str, labels: dict) -> list[Observation]:
    """P-17: every superelevation printed on a drawing against the absolute IRC:SP:84 maximum.

    R-12 compares a curve with its peers and is blind to a curve that has none; this check needs no peer.
    Every HIP on every sheet of every drawing set is read, not the first occurrence only.
    """
    hips = _hips(con, case_id, labels)
    if not hips:
        return []
    seen, over = 0, []
    for d in sorted(hips, key=lambda d: labels[d]):
        for st, h in hips[d].items():
            for a in h.get("superelevation_pct", []):
                e = a["value_norm"]
                if not (isinstance(e, str) and re.fullmatch(r"\d+(?:\.\d+)?", e.strip())):
                    continue                           # NC / NR: normal camber, no superelevation
                seen += 1
                if float(e) > irc.E_MAX_PCT + 1e-9:
                    r = h.get("radius_m", [{}])[0].get("value_norm")
                    v = h.get("design_speed_kmph", [{}])[0].get("value_norm")
                    over.append(dict(doc=labels[d], hip=st, page=a["page_no"], e=float(e), radius=r, speed=v, a=a))
    src = irc.RULES["E_MAX"].source
    if not seen:
        return [Observation(check_id="P-17", family="technical", status=UNEVALUABLE, key="e-max", datum="DESIGN",
                            title="Superelevation not checked against the 7% maximum: no superelevation value was read",
                            summary="P-17 reads e(%) beside each HIP on the drawings; none carried a number.")]
    if not over:
        return [Observation(
            check_id="P-17", family="technical", status=PASS,
            title=f"Superelevation within the {irc.E_MAX_PCT:g}% maximum at all {seen} values on the drawings",
            summary=f"Every superelevation printed beside a HIP is at most {irc.E_MAX_PCT:g}% ({src}).",
            datum="DESIGN", key="e-max")]
    return [Observation(
        check_id="P-17", family="technical", status=FINDING,
        title=(f"Superelevation above the {irc.E_MAX_PCT:g}% maximum: "
               + "; ".join(f"{o['e']:g}% at HIP {o['hip']}" for o in over[:3])
               + (f" (+{len(over) - 3} more)" if len(over) > 3 else "")),
        summary=("; ".join(f"{o['doc']} p{o['page']} HIP {o['hip']} (R {o['radius']} m, {o['speed']} km/h): "
                           f"e = {o['e']:g}%" for o in over[:6])
                 + f". The limit applies to every curve, peer or not ({src})."),
        impact=P.SAFETY_CRITICAL, base_priority=P.MAJOR, datum="DESIGN", cites_chainage=True, key="e-max",
        detail=dict(limit_pct=irc.E_MAX_PCT, curves=[dict(drawing=o["doc"], page=o["page"], hip=o["hip"], e_pct=o["e"],
                                                          radius_m=o["radius"], speed_kmph=o["speed"]) for o in over]),
        evidence=[ev(o["a"], note=f"limit {irc.E_MAX_PCT:g}%") for o in over[:10]])]


def run(con, case_id: str) -> list[Observation]:
    labels = doc_labels(con, case_id)
    pvis = load_pvis(con, case_id, labels)
    out = profile_rederivation(con, case_id, labels, pvis)
    vobs, ks = vertical_rules(case_id, pvis) if pvis else ([], [])
    hobs, rs = horizontal_rules(con, case_id, labels)
    return (out + vobs + hobs + rule_self_validation(ks, rs) + superelevation(con, case_id, labels, rs)
            + superelevation_max(con, case_id, labels))
