"""Arithmetic inside one table.

A-01  Length = To − From on every interval row (tables other than TCS, which intervals.py covers).
A-02  A printed total equals the sum of the rows it closes: rows since the previous total,
      all rows above, or the previous sub-totals — whichever the layout implies.
Cost abstracts are excluded from A-02: their totals carry formula labels (formula.py).

Column type decides the tolerance — never a global threshold:
  DERIVED  values computed by a factor and rounded to an integer per row (PCU, AADT, ESAL, VDF,
           MSA …). Each row carries up to ±0.5 of rounding, so the total may differ from the sum
           by up to rows × 0.5. Differences inside that are rounding: not findings, but recorded
           per document as a 'note' observation, so it is visible that they were looked at.
  EXACT    everything else — counts (trees, nos, vehicles) and measured lengths. Tolerance 0.
A total row whose label names another measure ('Total PCU', 'Total CVPD') is not the sum of its
column: it is a weighted or partial total, and is not compared.
"""
from __future__ import annotations

import re

from app.observe import priority as P
from app.observe.observation import FINDING, NOTE, PASS, UNEVALUABLE, Observation, ev
from app.validate.completeness import table_extraction_gaps
from app.validate.data import TableData, tables

ADDITIVE = re.compile(r"(?i)length|nos|number|no_of|qty|quantity|trees|area|count|^total")
NOT_ADDITIVE = re.compile(r"(?i)chainage|sr_no|width|height|skew|rate|speed|ch_from|ch_to|index|cum|span")
# measurement and abstract sheets have their own arithmetic (validate/quantity.py)
SKIP_TYPES = {"TCS_SEGMENT", "COST_LINE", "EARTHWORK_STATION", "RATE_ITEM",
              "MEASURE_ITEM", "MEASURE_ROW", "MEASURE_LENGTH_SUM", "MEASURE_INPUT", "BOQ_ITEM"}


def _tol(v: float) -> float:
    """Implicit sub-total detection only (a row is a sub-total when it matches the rows above)."""
    return 0.5 if abs(v) >= 10 else 0.005


DERIVED_RE = re.compile(r"(?i)pcu|aadt|annual[_ ]average[_ ]daily|average[_ ]daily[_ ]traffic|\besal\b|"
                        r"\bvdf\b|\bmsa\b|factor|equivalent")
# a total row naming another measure: weighted (PCU) or partial (commercial vehicles only)
QUALIFIED_TOTAL_RE = re.compile(r"(?i)\btotal\s+(pcu|cvpd|cv\b|commercial|esal|msa|vdf|%|percent|average|mean)")
EXACT_EPS = 1e-6          # float noise on decimal lengths; an exact column has no tolerance beyond this
CAPTION_RE = re.compile(r"^\s*Table\s+[\dA-Z]+(?:[-.]\d+)*\b.*$", re.M)


def caption(con, t: TableData) -> str:
    """The 'Table N-N …' line printed above a PDF table, if any (it may name AADT or PCU)."""
    if con is None:
        return ""
    pages = _pages(t)
    if not pages:
        return ""
    row = con.execute("SELECT text FROM pages WHERE doc_id=? AND page_no=?", (t.doc_id, pages[0])).fetchone()
    text = (row["text"] if row else "") or ""
    first = next((h.split()[0] for h in t.headers.values() if h and h.split()), None)
    # the header line itself (at a line start), not the word inside a sentence ('Locations')
    m = re.search(r"(?m)^\s*" + re.escape(first) + r"\b", text) if first else None
    stop = m.start() if m else len(text)
    caps = [m for m in CAPTION_RE.finditer(text) if m.start() < stop]
    return caps[-1].group(0).strip() if caps else ""


def column_type(attr: str, cap: str = "") -> str:
    return "DERIVED" if DERIVED_RE.search(attr) or DERIVED_RE.search(cap) else "EXACT"


def tolerance(kind: str, n_rows: int) -> float:
    return n_rows * 0.5 if kind == "DERIVED" else EXACT_EPS


def _qualified(label: str) -> bool:
    """Every 'Total …' on the row names another measure. 'Total CVPD' is; 'Total Nos. of Vehicle :
    Total PCU' is not — that row closes a count column and a PCU column side by side."""
    phrases = re.findall(r"(?i)\btotal\b[^:;|]*", label)
    return bool(phrases) and all(QUALIFIED_TOTAL_RE.search(ph) for ph in phrases)


def _measures(label: str, attr: str) -> bool:
    """A 'Total PCU' row does close a column that is itself PCU."""
    return any(m.group(1).lower() in attr.lower() for m in QUALIFIED_TOTAL_RE.finditer(label))


def _total_label(r) -> str:
    return " ".join(str(a["value_raw"]) for a in r.attrs.values()
                    if a.get("value_raw") and r.num(a["attribute"]) is None)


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


def column_totals(chain: list[TableData], con=None, sink: dict | None = None) -> list[Observation]:
    """sink, when given, collects what was looked at and not reported: 'rounding' (DERIVED
    differences inside rows × 0.5) and 'qualified' (labelled totals that are not column sums)."""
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
    cap = caption(con, t)
    kinds = {a: column_type(a, cap) for a in attrs}
    qualified = [r for r in rows if r.kind == "total" and _qualified(_total_label(r))]
    if sink is not None:
        sink.setdefault("qualified", []).extend(
            dict(table=label, row=r.row_no, label=_total_label(r),
                 columns_not_compared=sorted(a for a in attrs if not _measures(_total_label(r), a)))
            for r in qualified if any(not _measures(_total_label(r), a) for a in attrs))
    qualified_ids = {r.record_id for r in qualified}
    ok, bad, rounded = [], [], []
    for attr in sorted(attrs):
        prev_i = -1
        subtotals = []
        for i, r in enumerate(rows):
            if r.kind != "total" and r.record_id not in sub:
                continue
            if r.record_id in qualified_ids and not _measures(_total_label(r), attr):
                continue   # 'Total PCU' under a vehicle-count column, 'Total CVPD': not this column's sum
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
            counts = {"rows since previous total": len(section), "all rows above": len(above),
                      "previous sub-totals": len(subtotals)}
            prev_i = i
            subtotals.append(stated)
            if r.record_id in sub:
                continue  # an implicit sub-total was identified by matching; nothing more to test
            cands = {k: v for k, v in cands.items() if v is not None}
            if not cands:
                continue
            kind = kinds[attr]
            exact = next((k for k, v in cands.items() if abs(v - stated) <= EXACT_EPS), None)
            within = next((k for k, v in cands.items() if abs(v - stated) <= tolerance(kind, counts[k])), None)
            if exact:
                ok.append((attr, r, stated, exact))
            elif within:      # DERIVED only: an EXACT column's tolerance is EXACT_EPS
                ok.append((attr, r, stated, within))
                rounded.append(dict(table=label, attribute=attr, row=r.row_no, stated=stated,
                                    computed=round(cands[within], 6), difference=round(stated - cands[within], 6),
                                    rows=counts[within], tolerance=tolerance(kind, counts[within])))
            else:
                k, v = min(cands.items(), key=lambda kv: abs(kv[1] - stated))
                bad.append((attr, r, stated, v, k, counts[k] or len(section) or len(above)))
    if sink is not None:
        sink.setdefault("rounding", []).extend(rounded)
    out = []
    for attr, tr, stated, v, how, n in bad:
        out.append(Observation(
            check_id="A-02", family="internal", status=FINDING,
            title=f"Stated total {stated:,.6g} ≠ Σ of {n} rows {v:,.6g} ({attr}) — {label}",
            summary=(f"The total row states {stated:,.6g} for '{attr}'; the {how} ({n} rows) sum to "
                     f"{v:,.6g}, a difference of {stated - v:+,.6g}."),
            impact=P.QUANTITY, base_priority=P.MINOR, method="exact", key=f"{t.table_id}:{attr}:{tr.record_id}",
            detail=dict(attribute=attr, stated=stated, computed=v, basis=how, rows_summed=n,
                        column_type=kinds[attr], tolerance=tolerance(kinds[attr], n), caption=cap,
                        tables=[x.label for x in chain]),
            evidence=[ev(tr.attrs[attr], note="stated total")]))
    if ok and not bad:
        out.append(Observation(
            check_id="A-02", family="internal", status=PASS,
            title=(f"All {len(ok)} printed totals equal the sum of their rows"
                   + (f" ({len(rounded)} within DERIVED rounding)" if rounded else "") + f" — {label}"),
            summary="; ".join(f"{a}: {s:,.6g} ({how})" for a, tr, s, how in ok[:6]),
            method="exact", key=f"{t.table_id}:pass",
            detail=dict(totals=[dict(attribute=a, stated=s, basis=how) for a, tr, s, how in ok],
                        implicit_subtotals=len(sub), tables=[x.label for x in chain])))
    return out


def rounding_notes(by_doc: dict[str, dict]) -> list[Observation]:
    """One 'note' per document: what A-02 looked at and did not report, and why."""
    out = []
    for doc, sink in sorted(by_doc.items()):
        rnd, qual = sink.get("rounding", []), sink.get("qualified", [])
        if not rnd and not qual:
            continue
        tabs = sorted({x["table"] for x in rnd})
        dist: dict[int, int] = {}
        for x in rnd:
            k = int(round(abs(x["difference"])))
            dist[k] = dist.get(k, 0) + 1
        within = " or ".join(f"±{k}" for k in sorted(dist) if k) or "±0"
        parts = []
        if rnd:
            parts.append(f"{len(rnd)} rounding differences across {len(tabs)} tables, all within {within}, "
                         f"suppressed as rounding")
        if qual:
            parts.append(f"{len(qual)} labelled totals not compared as column sums "
                         f"({', '.join(sorted({q['label'] for q in qual}))})")
        summary = ("DERIVED columns (PCU, AADT, ESAL, VDF, MSA …) are factored and rounded per row; a total may "
                   "differ from the sum of its rows by up to rows × 0.5. Differences inside that tolerance are "
                   "recorded here, not reported as findings. EXACT columns (counts, lengths) have no tolerance. "
                   "Distribution of |difference|: " + ", ".join(f"{k}: {n}" for k, n in sorted(dist.items())) + "."
                   if rnd else "Weighted or partial totals are not the sum of their column.")
        out.append(Observation(
            check_id="A-02", family="internal", status=NOTE, title=f"{doc}: " + "; ".join(parts),
            summary=summary, method="exact", key=f"note:{doc}",
            detail=dict(rounding=rnd, by_table={tb: sum(1 for x in rnd if x["table"] == tb) for tb in tabs},
                        abs_difference_counts={str(k): n for k, n in sorted(dist.items())}, qualified_totals=qual)))
    return out


def run(con, case_id: str) -> list[Observation]:
    out = []
    tabs = [t for t in tables(con, case_id) if not ({r.entity_type for r in t.rows} & SKIP_TYPES)]
    tabs.sort(key=lambda t: (t.doc, t.doc_id, (_pages(t) or [0])[0], t.table_id))
    for t in tabs:
        o = length_rows(t)
        if o:
            out.append(o)
    sinks: dict[str, dict] = {}
    for chain in chains(tabs):
        out.extend(column_totals(chain, con, sinks.setdefault(chain[0].doc, {})))
    return out + rounding_notes(sinks)
