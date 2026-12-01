"""Completeness: does an enumeration enumerate everything it numbers? (CHK-13 / I-06 family)

C-01  Serial numbers in a table run without gaps or repeats. A run restarts at 1 (a new
      group); a gap inside a run means a row the table claims and does not contain.

For PDF tables a gap is confirmed against the page text (strategy B): if a text line on the
table's pages begins with the missing serial, the table reader missed the row — an
extraction gap, recorded, not a finding. Schedule C p9 serial 8 is exactly that case.
"""
from __future__ import annotations

import re

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation, ev
from app.validate.data import tables

SERIAL_RE = re.compile(r"^\s*(\d{1,4})\s*\.?\s*$")


def serial(v) -> int | None:
    m = SERIAL_RE.match(str(v)) if v is not None else None
    return int(m.group(1)) if m else None


def runs(serials: list[tuple[int, object]]) -> list[list[tuple[int, object]]]:
    out, cur = [], []
    for n, row in serials:
        if cur and n == 1:
            out.append(cur)
            cur = []
        cur.append((n, row))
    if cur:
        out.append(cur)
    return out


def _page_lines(con, doc_id: str, pages: set[int]) -> list[str]:
    if not pages:
        return []
    q = ",".join("?" * len(pages))
    out = []
    for r in con.execute(f"SELECT text FROM pages WHERE doc_id=? AND page_no IN ({q})", [doc_id, *sorted(pages)]):
        out.extend((r["text"] or "").split("\n"))
    return out


def table_extraction_gaps(con, t) -> list[int]:
    """Serials missing from a PDF table's numbering that its pages do print: rows the reader missed."""
    pages = {a["page_no"] for r in t.rows for a in r.attrs.values() if a.get("page_no") is not None}
    if not pages:
        return []
    serials = [(serial(r.value("sr_no")), r) for r in t.rows]
    serials = [(n, r) for n, r in serials if n is not None]
    lines = None
    gaps = []
    for run_ in runs(serials):
        for i in range(1, len(run_)):
            for missing in range(run_[i - 1][0] + 1, run_[i][0]):
                lines = lines if lines is not None else _page_lines(con, t.doc_id, pages)
                if any(re.match(rf"^\s*{missing}\s*\.?(\s|$)", ln) for ln in lines):
                    gaps.append(missing)
    return gaps


def run(con, case_id: str) -> list[Observation]:
    out = []
    clean_tables, extraction_gaps = [], []
    for t in tables(con, case_id):
        serials = [(serial(r.value("sr_no")), r) for r in t.rows]
        serials = [(n, r) for n, r in serials if n is not None]
        if len(serials) < 5:
            continue
        problems = []
        for run_ in runs(serials):
            seen = set()
            for i, (n, r) in enumerate(run_):
                if n in seen:
                    problems.append(("repeated", n, r))
                seen.add(n)
                if i and n > run_[i - 1][0] + 1:
                    for missing in range(run_[i - 1][0] + 1, n):
                        problems.append(("missing", missing, r))
                elif i and n < run_[i - 1][0] and n != 1:
                    problems.append(("out of order", n, r))
        if not problems:
            clean_tables.append(t.label)
            continue
        pages = {a["page_no"] for r in t.rows for a in r.attrs.values() if a.get("page_no") is not None}
        if pages:  # PDF / pptx: confirm against the page text
            lines = _page_lines(con, t.doc_id, pages)
            kept = []
            for k, n, r in problems:
                starts = [ln for ln in lines if re.match(rf"^\s*{n}\s*\.?(\s|$)", ln)]
                if k == "missing" and starts:
                    extraction_gaps.append(f"{t.label}: serial {n} is on the page but not in the table")
                    continue
                kept.append((k, n, r))
            problems = kept
            if not problems:
                clean_tables.append(t.label)
                continue
        miss = [n for k, n, _ in problems if k == "missing"]
        rep = [n for k, n, _ in problems if k == "repeated"]
        order = [n for k, n, _ in problems if k == "out of order"]
        parts = []
        if miss:
            parts.append(f"serial {', '.join(map(str, miss[:10]))} absent")
        if rep:
            parts.append(f"serial {', '.join(map(str, rep[:10]))} repeated")
        if order:
            parts.append(f"serial {', '.join(map(str, order[:10]))} out of order")
        out.append(Observation(
            check_id="C-01", family="completeness", status=FINDING,
            title=f"Serial numbering: {'; '.join(parts)} — {t.label}",
            summary=(f"{len(serials)} numbered rows, {serials[0][0]}–{serials[-1][0]}: {'; '.join(parts)}."
                     + (" Confirmed against the page text." if pages else "")),
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="pattern" if pages else "exact", key=t.table_id,
            detail=dict(rows=len(serials), missing=miss, repeated=rep, out_of_order=order),
            evidence=[ev(r.attrs["sr_no"], note=f"{k} near this row" if k == "missing" else k)
                      for k, n, r in problems[:10]]))
    if clean_tables:
        out.append(Observation(
            check_id="C-01", family="completeness", status=PASS,
            title=f"Serial numbering complete in {len(clean_tables)} tables",
            summary="No gaps, repeats or reordering in: " + "; ".join(clean_tables[:12])
                    + (" …" if len(clean_tables) > 12 else "")
                    + (f" {len(extraction_gaps)} apparent gaps were rows the table reader missed (on the page, "
                       f"not in the table) and are not reported." if extraction_gaps else ""),
            method="exact", key="pass", detail=dict(tables=clean_tables, extraction_gaps=extraction_gaps)))
    return out
