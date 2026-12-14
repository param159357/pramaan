"""Quantity checks — the measurement sheet, the abstract, the rates and the earthwork totals.

R-13  Mes-MCW(RE) TCS length table vs the issued TCS Schedule, re-measured and priced at RA rates
I-15  One measurement sheet measures the same TCS code at different lengths in different items
I-16  A printed length sum in the measurement sheet ≠ the sum of the lengths above it
P-15  Measurement → abstract → RA chain: row arithmetic, Say → abstract quantity, RA rate, amount
I-01  Two unreconciled earthwork totals in MCW VOL, priced at the RA rates of the items that use them

Every rupee figure is potential financial exposure pending reconciliation: a request to reconcile,
never a finding of excess. Rates come from the RA sheet only.
"""
from __future__ import annotations

import re
from collections import defaultdict

from app import config
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.quantity import exposure as X
from app.quantity.derive import MES_SHEET, QuantityResult, analyse, load_abstract
from app.quantity.rates import ra_rates
from app.validate.data import doc_labels

EARTHWORK_SHEET = "MCW VOL"
QTY_TOL = 0.01

INNOCENT = ("Structures — bridges, grade separators, underpasses — are normally deducted from carriageway "
            "length because they are priced separately, and a shortfall of this order is consistent with "
            "that. So this is not '2 km of missing road'. What survives that explanation is the pattern: "
            "a structure deduction follows chainage, not TCS code, yet some codes carry no deduction at all "
            "while others are reduced. That is the question to put to the consultant.")


def _m(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v % 1 else f"{v:,.0f}"


def _items(nos: list[int]) -> str:
    """[6, 7, 8, 9, 10, 12] → '6–10, 12'."""
    nos = sorted(set(nos))
    out, i = [], 0
    while i < len(nos):
        j = i
        while j + 1 < len(nos) and nos[j + 1] == nos[j] + 1:
            j += 1
        out.append(str(nos[i]) if j - i < 2 else f"{nos[i]}–{nos[j]}")
        if j - i == 1:
            out[-1] = f"{nos[i]}, {nos[j]}"
        i = j + 1
    return ", ".join(out)


def _ref(q: QuantityResult, item: int) -> str:
    ab = q.abstract.get(item)
    return f" (RA {ab.reference})" if ab and ab.reference else ""


# ---- R-13 ---------------------------------------------------------------------

def r13(q: QuantityResult) -> list[Observation]:
    t = q.table
    if t is None:
        return [Observation(check_id="R-13", family="reconciliation", status=UNEVALUABLE,
                            title=f"{MES_SHEET}: no block measures every code of the issued TCS Schedule",
                            summary="The TCS length table could not be identified, so it is not compared.",
                            key="r13:none")]
    sched = q.schedule
    diffs = sorted(t.differing, key=lambda c: c.diff)
    exact = [c for c in t.codes if c.exact]
    short = sched.total - t.stated_total
    priced = [v for v in q.variances if v.rupees]
    changed = [v for v in q.variances if v.delta_row_unit and abs(v.delta_row_unit) > QTY_TOL]
    total_rs = q.priced_total
    all_negative = all(c.diff < 0 for c in diffs)
    title = (f"{MES_SHEET} measures {_m(t.stated_total)} m of carriageway against {_m(sched.total)} m in the "
             f"issued TCS Schedule — {len(diffs)} of {len(t.codes)} TCS codes short, {len(exact)} exact")
    largest = "; ".join(f"{c.code} short by {_m(-c.diff)} m ({_m(c.stated)} against {_m(c.issued)})"
                        for c in diffs[:3])
    summary = (f"The TCS-code length table in BOQ item {t.block.item} ('{t.block.basis or t.block.label}') totals "
               f"{_m(t.stated_total)} m; the issued TCS Schedule ({sched.label}, {sum(sched.segments.values())} "
               f"segments) totals {_m(sched.total)} m — a shortfall of {_m(short)} m. Largest gaps: {largest}. "
               + ("Every difference is negative. " if all_negative else "")
               + f"{len(exact)} codes ({', '.join(c.code for c in exact)}) carry no deduction at all while "
               f"{len(diffs)} are reduced. Re-measured at the issued lengths with Nos, width and depth held "
               f"fixed, {len(changed)} BOQ items change; priced at the RA rate of each item that is "
               f"{X.rupees(total_rs)} of potential financial exposure pending reconciliation — a request to "
               f"reconcile, not a finding of excess. {INNOCENT}")
    codes = []
    for code in sorted(sched.lengths, key=lambda c: (int(re.sub(r"\D", "", c) or 0), c)):
        cc = next((c for c in t.codes if c.code == code), None)
        codes.append(dict(code=code, issued_m=sched.lengths[code], segments=sched.segments[code],
                          measured_m=cc.stated if cc else None, difference_m=round(cc.diff, 2) if cc else None))
    blocks = [dict(item=c.block.item, block=c.block.label, basis=c.block.basis, comparison=c.kind,
                   share=c.share, codes=len(c.codes), measured_m=round(c.stated_total, 2),
                   issued_m=round(c.issued_total, 2), differing=len(c.differing),
                   not_measured=c.missing, reason=c.reason) for c in q.blocks]
    items = [dict(item=v.item.no, description=(v.item.description or "")[:90], reference=v.abs_item.reference
                  if v.abs_item else None, quantity_change=round(v.delta, 3) if v.delta is not None else None,
                  unit=v.unit, ra_rate=v.rate.rate if v.rate else None,
                  rupees=round(v.rupees, 2) if v.rupees is not None else None, note=v.note)
             for v in q.variances]
    evidence = []
    if t.block.length_sum:
        evidence.append(ev(t.block.length_sum, note=f"printed length sum, item {t.block.item}"))
    for c in diffs[:8]:
        evidence.append(ev(c.row.attrs["length_m"], note=f"{c.code} measured"))
        evidence += [ev(e, note=f"{c.code} in the issued schedule") for e in sched.evidence.get(c.code, [])[:1]]
    for v in priced[:6]:
        evidence.append(ev(v.rate.evidence, note=f"RA rate for item {v.item.no}"))
    return [Observation(
        check_id="R-13", family="reconciliation", status=FINDING, title=title, summary=summary,
        impact=P.QUANTITY, base_priority=P.MAJOR, magnitude=dict(share=short / sched.total, rupees=total_rs),
        method="exact", datum=config.DATUM_DESIGN, key="r13",
        detail=dict(measured_m=round(t.stated_total, 2), issued_m=sched.total, shortfall_m=round(short, 2),
                    codes_differ=len(diffs), codes_exact=len(exact), all_negative=all_negative,
                    table_item=t.block.item, codes=codes, blocks=blocks, items=items,
                    priced_total_rs=round(total_rs, 2), explanation=INNOCENT),
        evidence=evidence)]


# ---- I-15 -------------------------------------------------------------------------

def i15(q: QuantityResult) -> list[Observation]:
    by_code = q.lengths_by_code()
    multi = {c: v for c, v in by_code.items() if len(v) > 1}
    # a code measured in one item only cannot disagree with itself: a pass needs codes measured in two or more
    repeated = sum(1 for v in by_code.values() if sum(len(i) for i in v.values()) > 1)
    if not multi and not repeated:
        return [Observation(check_id="I-15", family="internal", status=UNEVALUABLE, key="i15",
                            title=f"{MES_SHEET}: TCS lengths across BOQ items not compared — no TCS code with a "
                                  f"length was read in two or more items",
                            summary=f"{len(by_code)} code(s) read with a length.")]
    if not multi:
        return [Observation(check_id="I-15", family="internal", status=PASS,
                            title=f"{MES_SHEET} measures each TCS code at one length in every BOQ item",
                            summary=f"{len(by_code)} codes, one length each.", key="i15")]
    sched = q.schedule
    # blocks that measure every code at its issued length, beside blocks that reduce the same codes
    full = [c for c in q.blocks if c.kind == "direct" and len(c.codes) > 2 and not c.differing]
    lines = []
    for c in full:
        reduced = sorted({o.block.item for o in q.blocks if o.kind == "direct" and o.differing
                          and {x.code for x in o.differing} & {x.code for x in c.codes}})
        lines.append(f"item {c.block.item}{_ref(q, c.block.item)} uses the issued length on all {len(c.codes)} "
                     f"codes it measures, while items {_items(reduced)} use reduced lengths for the same codes")
    for code in sorted(multi):
        uses = multi[code]
        if any(len(items) == 1 for items in uses.values()) and len(uses) == 2 and not any(
                c.block.item in sum(uses.values(), []) for c in full):
            parts = [f"{_m(L)} m in item{'s' if len(i) > 1 else ''} {_items(i)}" for L, i in
                     sorted(uses.items(), key=lambda kv: len(kv[1]))]
            lines.append(f"{code} is {' and '.join(parts)} (issued {_m(sched.lengths[code])} m)")
    title = (f"{MES_SHEET} measures {len(multi)} TCS codes at more than one length across its BOQ items")
    summary = ("Within one measurement sheet the same TCS code is given different lengths in different items: "
               + "; ".join(lines) + ". A deduction for structures, if that is what the reduced lengths are, "
               "should apply to every layer laid over the same ground.")
    evidence = []
    for code in sorted(multi)[:6]:
        for L, items in multi[code].items():
            blk = next(c for c in q.blocks if c.kind == "direct" and c.block.item == items[0])
            cc = next(x for x in blk.codes if x.code == code)
            evidence.append(ev(cc.row.attrs["length_m"], note=f"{code} in item {items[0]}"))
    return [Observation(
        check_id="I-15", family="internal", status=FINDING, title=title, summary=summary,
        impact=P.QUANTITY, base_priority=P.MAJOR, method="exact", datum=config.DATUM_DESIGN, key="i15",
        detail=dict(codes={c: {_m(L): i for L, i in v.items()} for c, v in sorted(multi.items())},
                    issued={c: sched.lengths[c] for c in multi},
                    full_length_items=[c.block.item for c in full]),
        evidence=evidence)]


# ---- I-16 -------------------------------------------------------------------------

def i16(q: QuantityResult) -> list[Observation]:
    groups: dict[tuple, list] = defaultdict(list)
    ok = 0
    for c in q.blocks:
        b = c.block
        if not b.length_sum:
            continue
        printed = float(b.length_sum["value_norm"])
        rows = sum(b.lengths.values())
        if abs(printed - rows) <= QTY_TOL:
            ok += 1
            continue
        gap = rows - printed
        omitted = [r.code for r in b.rows if abs((r.num("length_m") or 0) - gap) <= QTY_TOL]
        groups[(round(printed, 2), round(rows, 2), tuple(omitted))].append(b)
    if not groups:
        return [Observation(check_id="I-16", family="internal", status=PASS,
                            title=f"Every printed length sum in {MES_SHEET} equals the lengths above it",
                            summary=f"{ok} printed length sums checked.", key="i16")]
    out = []
    for (printed, rows, omitted), blocks in groups.items():
        items = [b.item for b in blocks]
        why = f" — the sum leaves out {', '.join(omitted)} ({_m(rows - printed)} m)" if omitted else ""
        out.append(Observation(
            check_id="I-16", family="internal", status=FINDING,
            title=f"Printed length sum {_m(printed)} m ≠ Σ of the lengths above it {_m(rows)} m in {MES_SHEET} "
                  f"item{'s' if len(items) > 1 else ''} {_items(items)}{why}",
            summary=(f"The block's printed length sum states {_m(printed)} m; its rows add to {_m(rows)} m. "
                     "The quantities are computed row by row, so the printed sum does not change them — but a "
                     "reviewer reconciling lengths from the printed sum would be misled."),
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="exact", key=f"i16:{printed}:{rows}",
            detail=dict(printed=printed, rows=rows, omitted=list(omitted), items=items, sums_that_agree=ok),
            evidence=[ev(b.length_sum, note=f"printed length sum, item {b.item}") for b in blocks]))
    return out


# ---- P-15 -------------------------------------------------------------------------

def p15(q: QuantityResult, con, case_id: str) -> list[Observation]:
    bad_rows, n_rows = [], 0
    for it in q.items:
        for b in it.blocks:
            for r in b.rows:
                stated, calc = r.num("quantity"), r.recomputed()
                if stated is None or calc is None:
                    continue
                n_rows += 1
                if abs(stated - calc) > max(QTY_TOL, 1e-6 * abs(stated)):
                    bad_rows.append((it.no, r, stated, calc))
    bad_say, bad_rate, bad_amt, unpriced = [], [], [], []
    mes = {it.no: it for it in q.items}
    for no, ab in sorted(q.abstract.items()):
        it = mes.get(no)
        say = it.attrs.get("say") if it else None
        aq = ab.num("quantity")
        if aq is None:
            continue                    # the abstract's quantity was not read: nothing to compare, not a mismatch
        if say is None or abs(float(say["value_norm"]) - aq) > QTY_TOL:
            bad_say.append((no, say, ab))
        ra = q.rates.get(ab.reference or "")
        if ra is None:
            unpriced.append(no)
        elif ab.num("rate") is None or abs(ab.num("rate") - ra.rate) > 0.005:
            bad_rate.append((no, ab, ra))
        amt, rate = ab.num("amount_rs"), ab.num("rate")
        if aq is not None and rate is not None and amt is not None and abs(aq * rate - amt) > 0.5:
            bad_amt.append((no, ab, aq * rate))
    n = len(q.abstract)
    # RA carries a second RATE column (H); the abstract follows the first (C)
    alt = [a for a in con.execute("SELECT COUNT(*) n, SUM(CASE WHEN r.value_norm<>h.value_norm THEN 1 ELSE 0 END) d"
                                  " FROM assertions r JOIN assertions h ON h.record_id=r.record_id AND h.attribute"
                                  "='rate_alt' WHERE r.case_id=? AND r.entity_type='RATE_ITEM' AND r.attribute='rate'",
                                  (case_id,))][0]
    detail = dict(rows_checked=n_rows, row_errors=[dict(item=i, row=r.row_no, code=r.code, stated=s, computed=c)
                                                   for i, r, s, c in bad_rows],
                  items=n, say_mismatch=[x[0] for x in bad_say], rate_mismatch=[x[0] for x in bad_rate],
                  amount_mismatch=[x[0] for x in bad_amt], not_in_ra=unpriced,
                  ra_second_rate_column=dict(rows=alt["n"], differ=alt["d"]))
    out = []
    if not (bad_rows or bad_say or bad_rate or bad_amt or unpriced):
        out.append(Observation(
            check_id="P-15", family="internal", status=PASS,
            title=(f"{MES_SHEET} → abstract → RA: {n_rows} measured rows, {n} of {n} items carried to the abstract "
                   f"at the RA rate with amount = quantity × rate"),
            summary=(f"Every TCS row equals Nos × Length × Width (× Depth) ({n_rows} rows); each item's 'Say' "
                     f"quantity is the abstract quantity ({n}/{n}); each abstract rate is the RA rate of its "
                     f"reference ({n}/{n}); each amount is quantity × rate ({n}/{n}). The RA sheet carries a second "
                     f"RATE column (H) that differs on {alt['d'] or 0} of {alt['n'] or 0} rows; the abstract follows "
                     "column C, and so does every price in PRAMAAN."),
            method="exact", key="p15", detail=detail))
        return out
    for no, r, s, c in bad_rows:
        out.append(Observation(
            check_id="P-15", family="internal", status=FINDING,
            title=f"{MES_SHEET} item {no}, {r.code}: quantity {s:,.3f} ≠ Nos × L × W × D {c:,.3f}",
            summary=f"Row {r.row_no} states {s:,.3f}; its own dimensions give {c:,.3f}.",
            impact=P.QUANTITY, base_priority=P.MINOR, method="exact", key=f"p15:row:{r.row_no}",
            evidence=[ev(r.attrs["quantity"])]))
    for no, say, ab in bad_say:
        out.append(Observation(
            check_id="P-15", family="internal", status=FINDING,
            title=f"Abstract item {no} quantity ≠ {MES_SHEET} 'Say' quantity",
            summary=f"Abstract {ab.num('quantity')}; measurement {None if say is None else say['value_raw']}.",
            impact=P.QUANTITY, base_priority=P.MINOR, method="exact", key=f"p15:say:{no}",
            evidence=[ev(ab.attrs["quantity"])] + ([ev(say)] if say else [])))
    for no, ab, ra in bad_rate:
        out.append(Observation(
            check_id="P-15", family="internal", status=FINDING,
            title=f"Abstract item {no} rate {ab.num('rate')} ≠ RA rate {ra.rate} for {ab.reference}",
            summary="The abstract does not use the RA rate of its own reference.",
            impact=P.FINANCIAL, base_priority=P.MINOR, method="exact", key=f"p15:rate:{no}",
            evidence=[ev(ab.attrs["rate"]), ev(ra.evidence)]))
    for no, ab, calc in bad_amt:
        out.append(Observation(
            check_id="P-15", family="internal", status=FINDING,
            title=f"Abstract item {no} amount ≠ quantity × rate ({calc:,.2f})",
            summary=f"Stated {ab.num('amount_rs'):,.2f}.", impact=P.FINANCIAL, base_priority=P.MINOR,
            method="exact", key=f"p15:amt:{no}", evidence=[ev(ab.attrs["amount_rs"])]))
    if unpriced:
        out.append(Observation(
            check_id="P-15", family="internal", status=UNEVALUABLE,
            title=f"Abstract items {_items(unpriced)}: reference not in RA — rate not checked",
            summary="Rates come only from RA; these references have no RA row.", key="p15:unpriced"))
    return out


# ---- I-01 -------------------------------------------------------------------------

def _earthwork_totals(con, case_id: str) -> dict[str, list[dict]]:
    labels = doc_labels(con, case_id)
    recs: dict[str, dict[str, dict]] = defaultdict(dict)
    for a in con.execute("SELECT * FROM assertions WHERE case_id=? AND sheet=? AND entity_type='SHEET_TOTAL'"
                         " ORDER BY row_no", (case_id, EARTHWORK_SHEET)):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        recs[a["record_id"]][a["attribute"]] = a
    out: dict[str, list[dict]] = defaultdict(list)
    # a side-block record whose value cell was not read (only its label) has nothing to reconcile
    for r in sorted((r for r in recs.values() if "value" in r), key=lambda r: r["value"]["row_no"]):
        lab = (r.get("label") or {}).get("value_norm") or ""
        kind = "cut" if re.search(r"(?i)\bcut\b", lab) else "fill" if re.search(r"(?i)\bfill\b", lab) else None
        if kind and r.get("value"):
            out[kind].append(r["value"])
    return out


def _columns(con, case_id: str) -> dict[str, tuple[float, str]]:
    """What the station columns of MCW VOL add up to: Σ cut volume, and the closing cumulative fill."""
    cut, fill_rows = 0.0, []
    n_cut = 0
    for a in con.execute("SELECT attribute, value_norm, row_no FROM assertions WHERE case_id=? AND sheet=?"
                         " AND entity_type='EARTHWORK_STATION'", (case_id, EARTHWORK_SHEET)):
        try:
            v = float(a["value_norm"])
        except (TypeError, ValueError):
            continue
        if re.match(r"^cut_volume", a["attribute"]):
            cut += v
            n_cut += 1
        elif re.match(r"^cum_fill_vol", a["attribute"]):
            fill_rows.append((a["row_no"], v))
    out = {}
    if n_cut:
        out["cut"] = (cut, f"Σ of the Cut Volume column ({n_cut:,} stations)")
    if fill_rows:
        out["fill"] = (max(fill_rows)[1], f"closing value of the cumulative Fill Volume column (row {max(fill_rows)[0]})")
    return out


def i01(con, case_id: str) -> list[Observation]:
    totals = _earthwork_totals(con, case_id)
    if not totals or all(len({round(float(v["value_norm"]), 2) for v in vs}) < 2 for vs in totals.values()):
        return []
    cols = _columns(con, case_id)
    abstract = load_abstract(con, case_id)
    rates = ra_rates(con, case_id)
    # which BOQ items consume each candidate total, and with what share
    inputs = list(con.execute("SELECT * FROM assertions WHERE case_id=? AND sheet=? AND entity_type='MEASURE_INPUT'",
                              (case_id, MES_SHEET)))
    by_rec: dict[str, dict[str, dict]] = defaultdict(dict)
    labels = doc_labels(con, case_id)
    for a in inputs:
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        by_rec[a["record_id"]][a["attribute"]] = a

    def consumers(value: float) -> list[dict]:
        out = []
        for attrs in by_rec.values():
            hit = next((k for k, a in attrs.items() if k != "boq_item" and a["value_norm"] is not None
                        and _close(a["value_norm"], value)), None)
            if not hit or "boq_item" not in attrs:
                continue
            item = int(float(attrs["boq_item"]["value_norm"]))
            q = attrs.get("quantity")
            share = float(q["value_norm"]) / value if q is not None and hit != "quantity" else 1.0
            ab = abstract.get(item)
            ra = rates.get(ab.reference or "") if ab else None
            out.append(dict(item=item, share=round(share, 6), reference=ab.reference if ab else None,
                            rate=ra.rate if ra else None, rate_ev=ra.evidence if ra else None, cell=attrs[hit]))
        return sorted(out, key=lambda c: c["item"])

    comps, evidence = [], []
    for kind in ("cut", "fill"):
        vals = totals.get(kind, [])
        distinct = {round(float(v["value_norm"]), 2): v for v in vals}
        if len(distinct) < 2:
            continue
        (a_v, a), (b_v, b) = list(distinct.items())[:2]
        col = cols.get(kind)
        reconciled = next((x for x in (a_v, b_v) if col and abs(col[0] - x) <= 0.5), None)
        cons = {x: consumers(x) for x in (a_v, b_v)}
        used = [x for x in (a_v, b_v) if cons[x]]
        delta = abs(a_v - b_v)
        priced = [c for c in cons.get(used[0], []) if c["rate"] is not None] if used else []
        low = delta * min(c["rate"] for c in priced) if priced else None
        split = sum(delta * c["share"] * c["rate"] for c in priced) if priced else None
        comps.append(dict(kind=kind, first=a_v, second=b_v, variance=round(delta, 2),
                          reconciles_with_columns=reconciled, column_basis=col[1] if col else None,
                          used_by_boq=used[0] if len(used) == 1 else None,
                          consumers=[{k: v for k, v in c.items() if k not in ("rate_ev", "cell")} for c in priced],
                          rupees_lower=low, rupees_split=split))
        evidence += [ev(a, note=f"total {kind} (first)"), ev(b, note=f"total {kind} (second)")]
        for c in priced:
            evidence += [ev(c["cell"], note=f"item {c['item']} uses {X.indian(used[0])}"),
                         ev(c["rate_ev"], note=f"RA {c['reference']}")]
    if not comps:
        return []
    priced = [c for c in comps if c["rupees_lower"] is not None]
    low = sum(c["rupees_lower"] for c in priced)
    split = sum(c["rupees_split"] for c in priced)
    parts = []
    for c in comps:
        rate_txt = " / ".join(f"{c2['rate']:g} (RA {c2['reference']}, item {c2['item']}, share {c2['share']:g})"
                              for c2 in c["consumers"])
        parts.append(f"{c['kind']} {X.indian(c['first'])} vs {X.indian(c['second'])} cum, variance "
                     f"{X.indian(c['variance'])} cum" + (f" at {rate_txt}" if rate_txt else ""))
    rec = [c for c in comps if c["reconciles_with_columns"] is not None]
    rec_txt = "; ".join(f"the {c['kind']} figure {X.indian(c['reconciles_with_columns'])} equals the "
                        f"{c['column_basis']}" for c in rec)
    used_txt = ", ".join(f"{X.indian(c['used_by_boq'])} ({c['kind']})" for c in comps if c["used_by_boq"])
    title = (f"Two unreconciled earthwork totals in {EARTHWORK_SHEET}: "
             + " · ".join(f"{c['kind']} {X.indian(c['first'])} / {X.indian(c['second'])}" for c in comps)
             + f" — {X.crore(low)} potential financial exposure pending reconciliation")
    summary = (f"{EARTHWORK_SHEET} prints two adjacent, unlabelled pairs of Total Cut / Total Fill: "
               + "; ".join(parts) + ". "
               + (f"Of each pair, {rec_txt}; " if rec_txt else "")
               + (f"the measurement sheet carries {used_txt} into the BOQ. " if used_txt else "")
               + "The origin of the other figure is not stated. "
               f"Priced at the DPR's own RA rates, the variance is {X.crore(low)} with the whole cut variance at "
               f"the lower excavation rate, or {X.crore(split)} if it is split between soil and rock as the "
               "measurement sheet splits cut. This is a reconciliation request, not a finding of excess.")
    return [Observation(
        check_id="I-01", family="internal", status=FINDING, title=title, summary=summary,
        impact=P.FINANCIAL, base_priority=P.MAJOR, magnitude=dict(rupees=low), method="exact", key="i01",
        detail=dict(components=comps, rupees_lower=round(low, 2), rupees_split=round(split, 2),
                    basis="rates from the RA sheet only, at the reference of each BOQ item that uses the total"),
        evidence=evidence)]


def _close(v, target: float) -> bool:
    try:
        return abs(float(v) - target) <= 0.01
    except (TypeError, ValueError):
        return False


def run(con, case_id: str) -> list[Observation]:
    out: list[Observation] = list(i01(con, case_id))
    q = analyse(con, case_id)
    if q is None:
        return out
    out += r13(q) + i15(q) + i16(q) + p15(q, con, case_id)
    return out
