"""Printed formula label vs computed value (CHK-10 / I-02), and duplicate identifiers (I-11).

A cost abstract prints labels such as 'Total Project Cost (B+C+D+E):'. Each identifier is
resolved to the nearest row *above* the label that carries it in the Sr. No. column — a
total sums what precedes it. Then the printed figure is compared with the computed one.

  computed ≠ stated                  → finding
  identifier defined nowhere in table → finding (the label names a section that does not exist)
  identifier defined only below       → unevaluable (recorded, never guessed)
"""
from __future__ import annotations

import re
from collections import defaultdict

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, UNEVALUABLE, Observation, ev
from app.validate.data import Row, TableData, tables

LABEL_RE = re.compile(r"\(\s*([A-Za-z]{1,4}(?:\s*\+\s*[A-Za-z]{1,4})+)\s*\)\s*:?\s*$")
ID_RE = re.compile(r"^\(?\s*([A-Za-z]{1,4})\s*\)?$")
TOTAL_RE = re.compile(r"(?i)^\s*total\b")


def ident(sr: str | None) -> str | None:
    if not sr:
        return None
    m = ID_RE.match(str(sr).strip())
    return m.group(1) if m else None


def amount(r: Row) -> tuple[float | None, str | None, dict | None]:
    for attr, unit in (("amount_rs", "Rs"), ("amount_cr", "Rs Cr")):
        v = r.num(attr)
        if v is not None:
            return v, unit, r.attrs[attr]
    return None, None, None


def fmt(v: float, unit: str) -> str:
    return f"Rs {v / 1e7:,.2f} Cr" if unit == "Rs" else f"Rs {v:,.2f} Cr"


def _tol(stated: float, unit: str, n: int) -> float:
    return max(abs(stated) * 5e-5, 0.005 * n + 1e-9) if unit == "Rs Cr" else max(abs(stated) * 1e-6, 1.0)


def check_table(t: TableData) -> list[Observation]:
    rows = [r for r in t.rows if r.text("description")]
    ids: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        i = ident(r.value("sr_no"))
        if i:
            ids[i].append(r)
    out: list[Observation] = []
    passes, unevaluable = [], []

    for idx, r in enumerate(rows):
        desc = r.text("description")
        m = LABEL_RE.search(desc)
        stated, unit, a_cell = amount(r)
        if not m or stated is None:
            continue
        tokens = [x.strip() for x in m.group(1).split("+")]
        used, missing, later = [], [], []
        for tok in tokens:
            before = [x for x in ids.get(tok, []) if x.row_no < r.row_no]
            if before:
                used.append((tok, before[-1]))
            elif ids.get(tok):
                later.append(tok)
            else:
                missing.append(tok)
        label = f"({m.group(1).replace(' ', '')})"
        if missing:
            out.append(Observation(
                check_id="I-02", family="internal", status=FINDING,
                title=f"Printed formula {label} names a section that does not exist — {t.label}",
                summary=(f"'{desc}' refers to {', '.join('(' + x + ')' for x in missing)}, which no row of this "
                         f"table defines. The stated figure is {fmt(stated, unit)}."),
                impact=P.DOCUMENTATION, base_priority=P.MINOR, method="exact", key=f"{t.table_id}:{r.row_no}",
                detail=dict(label=label, missing=missing, stated=stated, unit=unit, table=t.label),
                evidence=[ev(r.attrs["description"]), ev(a_cell)]))
            continue
        if later:
            unevaluable.append(dict(row=r.row_no, label=desc, reason=f"{', '.join(later)} defined only below the label"))
            continue
        computed = sum(amount(x)[0] or 0 for _, x in used)
        terms = [dict(id=tok, row=x.row_no, description=x.text("description"),
                      value=fmt(amount(x)[0] or 0, unit)) for tok, x in used]
        evid = [ev(r.attrs["description"]), ev(a_cell, note="stated")] + \
               [ev(amount(x)[2], note=f"({tok})") for tok, x in used if amount(x)[2]]
        if abs(computed - stated) <= _tol(stated, unit, len(tokens)):
            passes.append(dict(row=r.row_no, label=desc, value=fmt(stated, unit)))
            continue
        # does any other reading of the identifiers reproduce the figure? (explains, never replaces)
        explain = _explain(tokens, ids, r, stated, unit)
        out.append(Observation(
            check_id="I-02", family="internal", status=FINDING,
            title=f"Printed formula {label} gives {fmt(computed, unit)}, stated {fmt(stated, unit)} — {t.label}",
            summary=(f"'{desc}' — adding the sections it names, as this table defines them above the label, gives "
                     f"{fmt(computed, unit)} against the stated {fmt(stated, unit)}."
                     + (f" The stated figure is reproduced by {explain}, so the total is coherent and the printed "
                        f"formula is what is wrong." if explain else "")),
            impact=P.DOCUMENTATION, base_priority=P.MAJOR, method="exact", key=f"{t.table_id}:{r.row_no}",
            detail=dict(label=label, stated=fmt(stated, unit), computed=fmt(computed, unit), terms=terms,
                        reproduced_by=explain, table=t.label),
            evidence=evid))

    # unlabelled 'Total …' directly after numbered line items: Σ of those items
    for r in rows:
        desc = r.text("description") or ""
        if not TOTAL_RE.match(desc) or LABEL_RE.search(desc):
            continue
        before = [x for x in rows if x.row_no < r.row_no]
        if not before or not all(re.fullmatch(r"\d+", str(x.value("sr_no") or "")) for x in before):
            continue
        stated, unit, a_cell = amount(r)
        if stated is None:
            continue
        computed = sum(amount(x)[0] or 0 for x in before)
        if abs(computed - stated) <= _tol(stated, unit, len(before)):
            passes.append(dict(row=r.row_no, label=desc, value=fmt(stated, unit), terms=len(before)))
        else:
            out.append(Observation(
                check_id="I-02", family="internal", status=FINDING,
                title=f"'{desc}' gives {fmt(computed, unit)} from its {len(before)} line items, stated "
                      f"{fmt(stated, unit)} — {t.label}",
                summary=f"Σ of the {len(before)} numbered items above is {fmt(computed, unit)}.",
                impact=P.FINANCIAL, base_priority=P.MAJOR, magnitude={"rupees": abs(computed - stated) *
                                                                      (1 if unit == "Rs" else 1e7)},
                method="exact", key=f"{t.table_id}:{r.row_no}",
                evidence=[ev(r.attrs["description"]), ev(a_cell)]))

    if passes or unevaluable:
        out.append(Observation(
            check_id="I-02", family="internal", status=PASS if passes else UNEVALUABLE,
            title=f"{len(passes)} printed totals reproduce their stated figure — {t.label}",
            summary=(f"{len(passes)} labelled or summed totals recompute exactly"
                     + (f"; {len(unevaluable)} could not be evaluated (identifiers defined only below the label)."
                        if unevaluable else ".")),
            method="exact", key=f"{t.table_id}:pass", detail=dict(passes=passes, unevaluable=unevaluable),
            evidence=[]))

    dup = {k: v for k, v in ids.items() if len(v) > 1}
    if dup:
        out.append(Observation(
            check_id="I-11", family="internal", status=FINDING,
            title=f"Section identifiers used twice: {', '.join('(' + k + ')' for k in dup)} — {t.label}",
            summary=("The same identifier labels different rows with different meanings, so any formula that "
                     "names it is ambiguous: " + "; ".join(
                         f"({k}) = " + " / ".join(f"'{x.text('description')}'" for x in v) for k, v in dup.items())),
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="exact", key=f"{t.table_id}:dup",
            detail=dict(duplicates={k: [dict(row=x.row_no, description=x.text("description"),
                                             value=(fmt(*amount(x)[:2]) if amount(x)[0] is not None else "—"))
                                        for x in v] for k, v in dup.items()}),
            evidence=[ev(x.attrs["sr_no"]) for v in dup.values() for x in v if "sr_no" in x.attrs]))
    return out


def _explain(tokens, ids, r, stated, unit) -> str | None:
    """Try substituting each identifier by the other row carrying it; report a reading that fits."""
    import itertools
    choices = []
    for tok in tokens:
        # a blank or zero row contributes nothing: reading it is the same as omitting the identifier
        cands = [x for x in ids.get(tok, []) if x.row_no < r.row_no and amount(x)[0]]
        choices.append([(tok, x) for x in cands] + [(tok, None)])
    # fewest omissions first, so the reading closest to the printed label is the one reported
    for combo in sorted(itertools.product(*choices), key=lambda c: sum(x is None for _, x in c)):
        total = sum(amount(x)[0] or 0 for _, x in combo if x is not None)
        if abs(total - stated) <= _tol(stated, unit, len(tokens)):
            parts = [f"({t})" if x is None else f"{t} at row {x.row_no}" for t, x in combo if x is not None]
            dropped = [t for t, x in combo if x is None]
            s = " + ".join(parts)
            return s + (f" (omitting {', '.join(dropped)})" if dropped else "")
    return None


def run(con, case_id: str) -> list[Observation]:
    out = []
    for t in tables(con, case_id, {"COST_LINE"}):
        out.extend(check_table(t))
    # the same wrong label in several documents is one defect that propagated: say so
    by_label = defaultdict(list)
    for o in out:
        if o.check_id == "I-02" and o.status == FINDING and "label" in o.detail:
            by_label[o.detail["label"]].append(o)
    for label, obs in by_label.items():
        if len(obs) > 1:
            for o in obs:
                others = [x.detail["table"] for x in obs if x is not o]
                o.summary += f" The same label is printed in {', '.join(others)}."
    return out
