"""Completeness: does an enumeration enumerate everything it numbers? (CHK-13 / I-06 family)

C-01  Serial numbers in a table run without gaps or repeats. A run restarts at 1 (a new
      group); a gap inside a run means a row the table claims and does not contain.

For PDF tables a gap is confirmed against the page text (strategy B): if a text line on the
table's pages begins with the missing serial, the table reader missed the row — an
extraction gap, recorded, not a finding. Schedule C p9 serial 8 is exactly that case.

What counts as a serial:
  - only the column whose header is a serial header ('Sr. No.', 'S. No.', 'Sl. No.', 'Item No.');
    a section number in the body text ('2. Description of Project Facilities') is never one —
    page text can only excuse a gap, never create a finding;
  - a table continued on the next page or slide (same serial header, numbering carrying on) is
    checked as one table, so a run split across pages is not reported as a gap.
Every finding quotes the page lines that carry the serials either side, so it can be checked
against the page without opening the table.
"""
from __future__ import annotations

import re

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation, ev
from app.validate.data import tables

SERIAL_RE = re.compile(r"^\s*(\d{1,4})\s*\.?\s*$")
SERIAL_HEAD_RE = re.compile(r"(?i)^\s*(?:sr|s|sl)\.?\s*no\b|^\s*item\s*no\b|^\s*serial\b")


def has_serial_column(t) -> bool:
    return any(SERIAL_HEAD_RE.search(h or "") for h in t.headers.values())


def _pages_of(t) -> list[int]:
    return sorted({a["page_no"] for r in t.rows for a in r.attrs.values() if a.get("page_no") is not None})


def _serials(t) -> list:
    return [(n, r) for n, r in ((serial(r.value("sr_no")), r) for r in t.rows) if n is not None]


def continued(tabs: list) -> list[list]:
    """Group a table with its continuation on the next page/slide: same document, next page,
    a serial header, and numbering that carries on (next first serial = last serial + 1 or + 2)."""
    out: list[list] = []
    for t in tabs:
        prev = out[-1] if out else None
        if prev and prev[-1].doc_id == t.doc_id and has_serial_column(t) and has_serial_column(prev[-1]):
            pp, tp = _pages_of(prev[-1]), _pages_of(t)
            ps, ts = _serials(prev[-1]), _serials(t)
            if pp and tp and tp[0] == pp[-1] + 1 and ps and ts and ts[0][0] != 1 and 1 <= ts[0][0] - ps[-1][0] <= 2:
                prev.append(t)
                continue
        out.append([t])
    return out


class _Joined:
    """A chain of tables seen as one: rows in order, label of the first plus '+n continued'."""
    def __init__(self, chain):
        self.chain = chain
        self.doc_id = chain[0].doc_id
        self.table_id = chain[0].table_id
        self.rows = [r for t in chain for r in t.rows]
        self.label = chain[0].label + (f" (+{len(chain) - 1} continued)" if len(chain) > 1 else "")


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


def _row_quote(r) -> str:
    """'<serial> <first text cell>' of a table row, with its page."""
    sr = r.value("sr_no")
    text = next((str(a["value_raw"]) for k, a in r.attrs.items() if k != "sr_no" and a.get("value_raw")
                 and not str(a["value_raw"]).replace(".", "").isdigit()), "")
    pg = next((a["page_no"] for a in r.attrs.values() if a.get("page_no") is not None), None)
    return f"{sr} {re.sub(chr(10), ' ', text)[:60]}".strip() + (f" (p{pg})" if pg else "")


def run(con, case_id: str) -> list[Observation]:
    out = []
    clean_tables, extraction_gaps = [], []
    tabs = sorted((t for t in tables(con, case_id) if has_serial_column(t)),
                  key=lambda t: (t.doc, (_pages_of(t) or [0])[0], t.table_id))
    for chain in continued(tabs):
        t = _Joined(chain)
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
        # quote the table's own rows (never a page line: '2. Description of …' is a heading, not a row)
        want = {m - 1 for m in miss} | {m + 1 for m in miss} | set(rep)
        quotes = [_row_quote(r) for n, r in serials if n in want]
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
            summary=(f"{len(serials)} numbered rows in the '{next(h for h in t.chain[0].headers.values() if SERIAL_HEAD_RE.search(h or ''))}' "
                     f"column, {serials[0][0]}–{serials[-1][0]}: {'; '.join(parts)}."
                     + (f" Pages {', '.join(map(str, sorted(pages)))}." if pages else "")
                     + (" Rows: " + " | ".join(f"“{q}”" for q in quotes[:6]) + "." if quotes else "")
                     + (" Confirmed against the page text." if pages else "")),
            impact=P.DOCUMENTATION, base_priority=P.MINOR, method="pattern" if pages else "exact", key=t.table_id,
            detail=dict(rows=len(serials), missing=miss, repeated=rep, out_of_order=order, rows_quoted=quotes,
                        tables=[x.label for x in t.chain]),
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
