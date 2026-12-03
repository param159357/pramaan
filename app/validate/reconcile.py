"""Reconciliation sweep across documents.

1. Entity sweep: every entity stated by two or more documents is compared attribute by
   attribute under its spec. Results are aggregated per entity type and document pair, so
   126 agreeing intervals are one pass, not 126 lines. (P-07 for TCS segments.)
2. Cost abstracts: line items of one abstract aligned with another's by identifier and
   description, amounts compared in Rs Cr at two decimals. (P-08: PATSC vs RECAP.)
"""
from __future__ import annotations

import re
from collections import defaultdict
from itertools import combinations

from rapidfuzz import fuzz

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation, ev
from app.validate.data import doc_labels, tables
from app.validate.formula import amount, ident
from app.validate.specs import SPECS, agree

CHECK_IDS = {"TCS_SEGMENT": "P-07"}
ENTITY_LABEL = {"TCS_SEGMENT": "TCS intervals"}


def entity_sweep(con, case_id: str) -> list[Observation]:
    labels = doc_labels(con, case_id)
    multi = [r["entity_key"] for r in con.execute(
        "SELECT entity_key FROM assertions WHERE case_id=? AND entity_key IS NOT NULL"
        " GROUP BY entity_key HAVING COUNT(DISTINCT doc_id) > 1", (case_id,))]
    if not multi:
        return []
    fname = {r["doc_id"]: r["filename"] for r in con.execute(
        "SELECT doc_id, filename FROM documents WHERE case_id=?", (case_id,))}
    by_entity: dict[str, dict[str, dict[str, dict]]] = defaultdict(lambda: defaultdict(dict))
    etype: dict[str, str] = {}
    q = ",".join("?" * len(multi))
    for a in con.execute(f"SELECT * FROM assertions WHERE case_id=? AND entity_key IN ({q})", [case_id, *multi]):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        by_entity[a["entity_key"]][a["doc_id"]][a["attribute"]] = a
        etype[a["entity_key"]] = a["entity_type"]
    # (entity_type, doc_a, doc_b) → attribute → [agree, differ, examples]
    agg: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [0, 0, []]))
    n_entities: dict[tuple, int] = defaultdict(int)
    first_key: dict[tuple, str] = {}
    for key, docs in by_entity.items():
        # pair order by filename: the doc id is not an order (it was a random uuid per ingest)
        for da, db in combinations(sorted(docs, key=lambda d: (fname.get(d, d), d)), 2):
            k = (etype[key], da, db)
            n_entities[k] += 1
            first_key.setdefault(k, key)
            for attr, spec in SPECS.items():
                a, b = docs[da].get(attr), docs[db].get(attr)
                if not a or not b:
                    continue
                res = agree(spec, a["value_norm"] or a["value_raw"], b["value_norm"] or b["value_raw"])
                if res is None:
                    continue
                slot = agg[k][attr]
                if res:
                    slot[0] += 1
                else:
                    slot[1] += 1
                    if len(slot[2]) < 20:
                        slot[2].append((key, a, b))
    out = []
    for k, attrs in agg.items():
        et, da, db = k
        la, lb = labels.get(da, da), labels.get(db, db)
        n = n_entities[k]
        rows = [dict(attribute=SPECS[at].label or at, agree=v[0], differ=v[1]) for at, v in attrs.items()]
        diffs = [(at, x) for at, v in attrs.items() for x in v[2]]
        what = ENTITY_LABEL.get(et, et)
        cid = CHECK_IDS.get(et, "R-SWEEP")
        if not diffs:
            main = attrs.get("tcs_code") or next(iter(attrs.values()))
            out.append(Observation(
                check_id=cid, family="reconciliation", status=PASS,
                title=f"{la} and {lb} agree on {main[0]} of {n} {what}",
                summary=(f"{n} {what} are stated by both documents; every compared attribute agrees: "
                         + "; ".join(f"{r['attribute']} {r['agree']}/{r['agree']}" for r in rows) + "."),
                method="exact", key=f"{et}:{da}:{db}", datum="DESIGN" if et == "TCS_SEGMENT" else None,
                detail=dict(entities=n, attributes=rows),
                evidence=[ev(a) for d in (da, db) for at, a in by_entity[first_key[k]][d].items()
                          if at in attrs][:6]))
        else:
            out.append(Observation(
                check_id=cid, family="reconciliation", status=FINDING,
                title=f"{la} and {lb} disagree on {len(diffs)} attribute values across {n} shared {what}",
                summary="; ".join(f"{r['attribute']}: {r['agree']} agree, {r['differ']} differ" for r in rows),
                impact=P.CONTRACTUAL, base_priority=P.MAJOR, method="exact", key=f"{et}:{da}:{db}",
                datum="DESIGN" if et == "TCS_SEGMENT" else None, cites_chainage=et == "TCS_SEGMENT",
                detail=dict(entities=n, attributes=rows,
                            differences=[dict(entity=key, attribute=at, a=a["value_raw"], b=b["value_raw"])
                                         for at, (key, a, b) in diffs]),
                evidence=[e for at, (key, a, b) in diffs[:10] for e in (ev(a), ev(b))]))
    return out


def _norm_desc(s: str) -> str:
    s = re.sub(r"(?i)^sub\s*estimate\s*no\.?\s*\w+\s*:\s*", "", s or "")
    s = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", " ", s)      # 'Multi-Lane' and 'Multi Lane' are the same words
    return re.sub(r"\s+", " ", s).strip().lower()


def _ident_or_num(r) -> str | None:
    sr = r.value("sr_no")
    return ident(sr) or (str(sr) if re.fullmatch(r"\d+", str(sr or "")) else None)


def _align(ta, tb):
    pairs, unmatched, used = [], [], set()
    for ra in ta.rows:
        da = ra.text("description")
        va, ua, ca = amount(ra)
        if not da or va is None:
            continue
        ia = _ident_or_num(ra)
        best, best_s = None, 0.0
        for rb in tb.rows:
            if rb.record_id in used or rb.text("description") is None or amount(rb)[0] is None:
                continue
            ib = _ident_or_num(rb)
            if (ia or ib) and ia != ib:
                continue
            sc = fuzz.token_set_ratio(_norm_desc(da), _norm_desc(rb.text("description")))
            if sc > best_s:
                best, best_s = rb, sc
        if best is None or best_s < 70:
            unmatched.append(da)
            continue
        used.add(best.record_id)
        vb, ub, cb = amount(best)
        cra = round(va / 1e7, 2) if ua == "Rs" else round(va, 2)
        crb = round(vb / 1e7, 2) if ub == "Rs" else round(vb, 2)
        pairs.append(dict(a=da, b=best.text("description"), a_cr=cra, b_cr=crb, agree=abs(cra - crb) < 0.005,
                          # exact rupee difference where both sides print rupees (not crores)
                          diff_rs=round(va - vb) if ua == ub == "Rs" else None,
                          score=best_s, ev=[ev(ca), ev(cb)]))
    return pairs, unmatched


def cost_abstracts(con, case_id: str) -> list[Observation]:
    """Align each cost abstract with its best counterpart in another document; compare at 2 dp of a crore."""
    tabs = [t for t in tables(con, case_id, {"COST_LINE"}) if any(r.text("description") for r in t.rows)]
    # best counterpart of each table *within each other document*: (table_id, other doc_id) → entry.
    # Ranked on aligned lines, then agreeing lines. One best overall dropped DPR Table 10-1, because
    # RECAP (HAM)'s single best partner is the PATSC slide (36 agreeing lines against DPR's 14).
    best: dict[tuple[str, str], tuple] = {}
    for ta, tb in combinations(tabs, 2):
        if ta.doc_id == tb.doc_id:
            continue
        pairs, unmatched = _align(ta, tb)
        score = (len(pairs), sum(p["agree"] for p in pairs))
        for x, other in ((ta, tb), (tb, ta)):
            k = (x.table_id, other.doc_id)
            if k not in best or score > best[k][0]:
                best[k] = (score, ta, tb, pairs, unmatched)
    out, seen = [], set()
    for score, ta, tb, pairs, unmatched in best.values():
        k = (ta.table_id, tb.table_id)
        if k in seen or len(pairs) < 5:
            continue
        # keep the pair only if each table is the other's best counterpart in its document
        if best[(ta.table_id, tb.doc_id)][1:3] != (ta, tb) or best[(tb.table_id, ta.doc_id)][1:3] != (ta, tb):
            continue
        seen.add(k)
        diffs = [p for p in pairs if not p["agree"]]
        n_items = len(pairs)
        common = dict(method="alignment", key=f"{ta.table_id}:{tb.table_id}",
                      detail=dict(rows=[{kk: v for kk, v in p.items() if kk != "ev"} for p in pairs],
                                  unmatched=unmatched))
        if not diffs:
            out.append(Observation(
                check_id="P-08", family="reconciliation", status=PASS,
                title=f"{ta.label} and {tb.label}: all {n_items} aligned cost lines agree (Rs Cr, 2 dp)",
                summary=(f"{n_items} line items, sub-totals and the total aligned by identifier and description; "
                         f"every amount agrees at two decimals of a crore."
                         + (f" {len(unmatched)} rows had no counterpart." if unmatched else "")),
                evidence=pairs[0]["ev"] + pairs[-1]["ev"], **common))
        else:
            delta = sum(abs(p["a_cr"] - p["b_cr"]) for p in diffs) * 1e7
            out.append(Observation(
                check_id="R-06", family="reconciliation", status=FINDING,
                title=f"{ta.label} and {tb.label}: {len(diffs)} of {n_items} cost lines differ",
                summary="; ".join(f"'{p['a']}' {p['a_cr']:.2f} vs {p['b_cr']:.2f} Cr" for p in diffs[:6]),
                impact=P.FINANCIAL, base_priority=P.MAJOR, magnitude={"rupees": delta},
                evidence=[e for p in diffs[:10] for e in p["ev"]], **common))
    return out


def run(con, case_id: str) -> list[Observation]:
    return entity_sweep(con, case_id) + cost_abstracts(con, case_id)
