"""Arithmetic inside one table.

A-01  Length = To − From on every interval row (tables other than TCS, which intervals.py covers).
A-02  A printed total equals the sum of the rows it closes: rows since the previous total,
      all rows above, or the previous sub-totals — whichever the layout implies.
Cost abstracts are excluded from A-02: their totals carry formula labels (formula.py).
"""
from __future__ import annotations

import re

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.validate.completeness import table_extraction_gaps
from app.validate.data import TableData, tables

ADDITIVE = re.compile(r"(?i)length|nos|number|no_of|qty|quantity|trees|area|count|^total")
NOT_ADDITIVE = re.compile(r"(?i)chainage|sr_no|width|height|skew|rate|speed|ch_from|ch_to|index|cum|span")
# measurement and abstract sheets have their own arithmetic (validate/quantity.py)
SKIP_TYPES = {"TCS_SEGMENT", "COST_LINE", "EARTHWORK_STATION", "RATE_ITEM",
              "MEASURE_ITEM", "MEASURE_ROW", "MEASURE_LENGTH_SUM", "MEASURE_INPUT", "BOQ_ITEM"}


def _tol(v: float) -> float:
    return 0.5 if abs(v) >= 10 else 0.005


def length_rows(t: TableData) -> Observation | None:
    rows = [r for r in t.rows if r.num("ch_from") is not None and r.num("ch_to") is not None
            and (r.num("length_m") is not None or r.num("length_km") is not None)]
    if len(rows) < 2:
        return None
    bad = []
    for r in rows:
        span = r.num("ch_to") - r.num("ch_from")
        stated = r.num("length_m") if r.num("length_m") is not None else r.num("length_km") * 1000
        if abs(span - stated) > 0.5:
            bad.append((r, span, stated))
    if not bad:
        return Observation(check_id="A-01", family="internal", status=PASS,
                           title=f"Length = To − From on all {len(rows)} rows — {t.label}",
                           summary=f"{len(rows)} interval rows; every stated length equals To − From.",
                           method="exact", key=t.table_id, datum="DESIGN", detail=dict(rows=len(rows)))
    attr = "length_m" if bad[0][0].num("length_m") is not None else "length_km"
    return Observation(
        check_id="A-01", family="internal", status=FINDING,
        title=f"Length ≠ To − From on {len(bad)} of {len(rows)} rows — {t.label}",
        summary="; ".join(f"row {r.row_no}: {r.text('ch_from')}–{r.text('ch_to')} spans {span:,.0f} m, "
                          f"stated {stated:,.0f} m" for r, span, stated in bad[:5]),
        impact=P.QUANTITY, base_priority=P.MINOR, method="exact", key=t.table_id,
        datum="DESIGN", cites_chainage=True,
        detail=dict(rows=[dict(row=r.row_no, frm=r.text("ch_from"), to=r.text("ch_to"), span=span, stated=stated)
                          for r, span, stated in bad]),
        evidence=[e for r, _, _ in bad[:10] for e in (ev(r.attrs["ch_from"]), ev(r.attrs["ch_to"]),
                                                       ev(r.attrs[attr]))])


def _additive(attrs) -> set[str]:
    return {a for a in attrs if ADDITIVE.search(a) and not NOT_ADDITIVE.search(a)}


def _pages(t: TableData) -> list[int]:
    return sorted({a["page_no"] for r in t.rows for a in r.attrs.values() if a.get("page_no") is not None})


def chains(tabs: list[TableData]) -> list[list[TableData]]:
    """Tables that are one logical table: consecutive tables of one sheet, or a table that
    continues on the next PDF page with the same quantity columns (Schedule C's tree table
    restarts on p23 with a collapsed header). A table that already closes with a total
    starts a new chain."""
    out: list[list[TableData]] = []
    for t in tabs:
        prev = out[-1][-1] if out else None
        joined = False
        if prev is not None and prev.doc_id == t.doc_id and not any(r.kind == "total" for r in prev.rows):
            pp, tp = _pages(prev), _pages(t)
            shared = _additive({a for r in prev.rows for a in r.attrs}) & _additive({a for r in t.rows for a in r.attrs})
            if pp and tp:
                joined = tp[0] == pp[-1] + 1 and bool(shared)
            elif not pp and not tp:
                joined = prev.where == t.where  # two tables of one workbook sheet
        if joined:
            out[-1].append(t)
        else:
            out.append([t])
    return out


def _mark_implicit_subtotals(rows, attrs) -> set[str]:
    """A row with no serial and no text whose quantities each equal the sum of the rows above it —
    since the last total, or since the start of its own table — is an unlabelled sub-total."""
    def table_of(r) -> str:
        return r.record_id.rsplit(":r", 1)[0]

    marked = set()
    start = 0
    for i, r in enumerate(rows):
        if r.kind == "total":
            start = i + 1
            continue
        if r.value("sr_no") is not None or any(r.text(a) and r.num(a) is None for a in r.attrs):
            continue
        hit = [a for a in attrs if r.num(a) is not None]
        if not hit:
            continue
        own = next(j for j in range(i + 1) if table_of(rows[j]) == table_of(r))
        for lo in sorted({start, own}):
            ok = True
            for a in hit:
                above = [x.num(a) for x in rows[lo:i] if x.kind != "total" and x.record_id not in marked
                         and x.num(a) is not None]
                if len(above) < 2 or abs(sum(above) - r.num(a)) > _tol(r.num(a)):
                    ok = False
                    break
            if ok:
                marked.add(r.record_id)
                break
    return marked


def column_totals(chain: list[TableData], con=None) -> list[Observation]:
    t = chain[0]
    label = t.label if len(chain) == 1 else f"{t.label} (+{len(chain) - 1} continued)"
    rows = [r for tt in chain for r in tt.rows]
    totals = [r for r in rows if r.kind == "total"]
    if not totals:
        return []
    attrs = _additive({a for r in totals for a in r.attrs})
    # a quantity column whose rows carry different units does not add up to anything
    units = {r.text("unit").strip().lower() for r in rows if r.kind != "total" and r.text("unit")}
    if len(units) > 1:
        return [Observation(check_id="A-02", family="internal", status=UNEVALUABLE,
                            title=f"Totals not checked: rows are in {len(units)} different units — {label}",
                            summary=f"Units {', '.join(sorted(units))[:120]}: a column sum would be meaningless.",
                            key=f"{t.table_id}:units")]
    # PDF tables: a total is judged only when every row of the table was read and confirmed
    if con is not None and any(a.get("page_no") is not None for r in rows for a in r.attrs.values()):
        gaps = [g for tt in chain for g in table_extraction_gaps(con, tt)]
        weak = sum(1 for r in rows if any((a.get("confidence") or 1) < 1 for a in r.attrs.values()))
        if gaps or weak:
            why = (f"serial {', '.join(map(str, gaps[:6]))} printed on the page but missed by the table reader"
                   if gaps else f"{weak} rows not confirmed by the page text")
            return [Observation(check_id="A-02", family="internal", status=UNEVALUABLE,
                                title=f"Totals not checked: {why} — {label}",
                                summary="Summing an incompletely read table would manufacture a discrepancy; "
                                        "recorded as extraction debt instead.",
                                key=f"{t.table_id}:gaps", detail=dict(gaps=gaps, unconfirmed_rows=weak))]
    sub = _mark_implicit_subtotals(rows, attrs)
    ok, bad = [], []
    for attr in sorted(attrs):
        prev_i = -1
        subtotals = []
        for i, r in enumerate(rows):
            if r.kind != "total" and r.record_id not in sub:
                continue
            stated = r.num(attr)
            if stated is None:
                prev_i = i
                continue
            data = [x for x in rows if x.kind != "total" and x.record_id not in sub]
            idx = {x.record_id: j for j, x in enumerate(rows)}
            section = [x.num(attr) for x in data if prev_i < idx[x.record_id] < i and x.num(attr) is not None]
            above = [x.num(attr) for x in data if idx[x.record_id] < i and x.num(attr) is not None]
            cands = {"rows since previous total": sum(section) if section else None,
                     "all rows above": sum(above) if above else None,
                     "previous sub-totals": sum(subtotals) if subtotals else None}
            prev_i = i
            subtotals.append(stated)
            if r.record_id in sub:
                continue  # an implicit sub-total was identified by matching; nothing more to test
            cands = {k: v for k, v in cands.items() if v is not None}
            if not cands:
                continue
            match = next((k for k, v in cands.items() if abs(v - stated) <= _tol(stated)), None)
            if match:
                ok.append((attr, r, stated, match))
            else:
                k, v = min(cands.items(), key=lambda kv: abs(kv[1] - stated))
                bad.append((attr, r, stated, v, k, len(section) or len(above)))
    out = []
    for attr, tr, stated, v, how, n in bad:
        out.append(Observation(
            check_id="A-02", family="internal", status=FINDING,
            title=f"Stated total {stated:,.6g} ≠ Σ of {n} rows {v:,.6g} ({attr}) — {label}",
            summary=(f"The total row states {stated:,.6g} for '{attr}'; the {how} ({n} rows) sum to "
                     f"{v:,.6g}, a difference of {stated - v:+,.6g}."),
            impact=P.QUANTITY, base_priority=P.MINOR, method="exact", key=f"{t.table_id}:{attr}:{tr.record_id}",
            detail=dict(attribute=attr, stated=stated, computed=v, basis=how, rows_summed=n,
                        tables=[x.label for x in chain]),
            evidence=[ev(tr.attrs[attr], note="stated total")]))
    if ok and not bad:
        out.append(Observation(
            check_id="A-02", family="internal", status=PASS,
            title=f"All {len(ok)} printed totals equal the sum of their rows — {label}",
            summary="; ".join(f"{a}: {s:,.6g} ({how})" for a, tr, s, how in ok[:6]),
            method="exact", key=f"{t.table_id}:pass",
            detail=dict(totals=[dict(attribute=a, stated=s, basis=how) for a, tr, s, how in ok],
                        implicit_subtotals=len(sub), tables=[x.label for x in chain])))
    return out


def run(con, case_id: str) -> list[Observation]:
    out = []
    tabs = [t for t in tables(con, case_id) if not ({r.entity_type for r in t.rows} & SKIP_TYPES)]
    tabs.sort(key=lambda t: (t.doc_id, (_pages(t) or [0])[0], t.table_id))
    for t in tabs:
        o = length_rows(t)
        if o:
            out.append(o)
    for chain in chains(tabs):
        out.extend(column_totals(chain, con))
    return out
