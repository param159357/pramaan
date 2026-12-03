"""T-09  Live error cells: #N/A, #VALUE!, #REF!, #DIV/0! … left in a delivered workbook.

The workbook profiler records every error cell with its address (sheets.error_cells). This check reports
them per workbook, broken down by error type and by sheet, and names the column each error sits in (the
header text above it), so the officer sees *what* failed — a TCS lookup, a rate, a quantity — not only how
many cells did. An error cell is a formula that no longer computes; whether a priced figure depends on it
is the question put to the consultant, not something this check asserts.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation

HEADER_ROWS = 6
PRICED = re.compile(r"(?i)\b(?:amount|quantity|qty|rate)\b")   # not 'cost': 'Year of publication of cost'


def _col(cell: str) -> str:
    return re.match(r"[A-Z]+", cell).group(0)


def _row(cell: str) -> int:
    return int(re.search(r"\d+", cell).group(0))


def column_headers(path: str, wanted: dict[str, set[str]]) -> dict[tuple[str, str], str]:
    """(sheet, column letter) → the last text found above the data in the first rows, for error columns."""
    out: dict[tuple[str, str], str] = {}
    if not path or not Path(path).exists():
        return out
    try:
        import openpyxl
        from openpyxl.utils import get_column_letter
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:          # headers are a convenience; the addresses are the evidence
        return out
    try:
        for sheet, cols in wanted.items():
            if sheet not in wb.sheetnames:
                continue
            for r in wb[sheet].iter_rows(min_row=1, max_row=HEADER_ROWS, values_only=True):
                for i, v in enumerate(r, 1):
                    c = get_column_letter(i)
                    if c in cols and isinstance(v, str) and v.strip() and not v.strip().startswith("#"):
                        out.setdefault((sheet, c), re.sub(r"\s+", " ", v).strip())   # the topmost text
    finally:
        wb.close()
    return out


def run(con, case_id: str) -> list[Observation]:
    out = []
    n_books = 0
    for d in con.execute("SELECT doc_id, filename, path, COALESCE(role_label, filename) doc FROM documents"
                         " WHERE case_id=? AND kind='xlsx' ORDER BY filename", (case_id,)).fetchall():
        if not con.execute("SELECT 1 FROM sheets WHERE doc_id=? LIMIT 1", (d["doc_id"],)).fetchone():
            continue                   # no sheet profile: nothing was read from this workbook
        n_books += 1
        cells = []
        for s in con.execute("SELECT sheet, sheet_index, n_error, error_cells FROM sheets WHERE doc_id=? AND n_error>0"
                             " ORDER BY sheet_index", (d["doc_id"],)):
            for e in json.loads(s["error_cells"] or "[]"):
                cells.append(dict(sheet=s["sheet"], cell=e["cell"], value=e["value"]))
        if not cells:
            continue
        wanted: dict[str, set[str]] = defaultdict(set)
        for c in cells:
            wanted[c["sheet"]].add(_col(c["cell"]))
        heads = column_headers(d["path"], wanted)
        by_type = Counter(c["value"] for c in cells)
        by_sheet: dict[str, Counter] = defaultdict(Counter)
        by_col: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for c in cells:
            by_sheet[c["sheet"]][c["value"]] += 1
            by_col[(c["sheet"], _col(c["cell"]))].append(c)
        types = ", ".join(f"{t} ×{n}" for t, n in sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0])))
        top_cols = sorted(by_col.items(), key=lambda kv: -len(kv[1]))[:6]
        col_txt = "; ".join(
            f"{sh}!{col}{' “' + heads[(sh, col)] + '”' if (sh, col) in heads else ''}: {len(cs)} "
            f"({', '.join(sorted({c['value'] for c in cs}))}, rows {_row(cs[0]['cell'])}–{_row(cs[-1]['cell'])})"
            for (sh, col), cs in top_cols)
        sheets = sorted(by_sheet.items(), key=lambda kv: -sum(kv[1].values()))
        # errors under a quantity / rate / amount header sit in figures that can be priced
        priced = {k: cs for k, cs in by_col.items() if PRICED.search(heads.get(k, ""))}
        n_priced = sum(len(cs) for cs in priced.values())
        priced_txt = (f" {n_priced} of them sit under quantity, rate or amount headers ("
                      + "; ".join(f"{sh}!{col} “{heads[(sh, col)]}” {len(cs)}" for (sh, col), cs in
                                  sorted(priced.items(), key=lambda kv: -len(kv[1]))[:6])
                      + "), so a priced figure may not compute." if priced else "")
        out.append(Observation(
            check_id="T-09", family="technical", status=FINDING,
            title=f"{len(cells)} live error cells in {d['doc']} ({types}) across {len(by_sheet)} sheet"
                  f"{'s' if len(by_sheet) > 1 else ''}",
            summary=(f"Largest columns: {col_txt}. By sheet: "
                     + ", ".join(f"{sh} {sum(c.values())}" for sh, c in sheets[:12])
                     + (f" and {len(sheets) - 12} more" if len(sheets) > 12 else "") + "." + priced_txt),
            impact=P.QUANTITY if priced else P.DOCUMENTATION, base_priority=P.MAJOR if priced else P.MINOR,
            method="exact", key=d["doc_id"],
            detail=dict(total=len(cells), by_type=dict(by_type), in_priced_columns=n_priced,
                        by_sheet={sh: dict(c) for sh, c in sheets},
                        columns=[dict(sheet=sh, column=col, header=heads.get((sh, col)), count=len(cs),
                                      types=sorted({c["value"] for c in cs}), cells=[c["cell"] for c in cs])
                                 for (sh, col), cs in sorted(by_col.items(), key=lambda kv: -len(kv[1]))]),
            evidence=[dict(doc_id=d["doc_id"], doc=d["doc"], sheet=cs[0]["sheet"], cell=cs[0]["cell"],
                           value=cs[0]["value"], note=f"{len(cs)} error cells in column {col}"
                           + (f" “{heads[(sh, col)]}”" if (sh, col) in heads else ""), confidence=1.0)
                      for (sh, col), cs in top_cols]))
    if n_books and not out:
        out.append(Observation(check_id="T-09", family="technical", status=PASS, key="pass", method="exact",
                               title=f"No live error cells in {n_books} workbook{'s' if n_books > 1 else ''}",
                               summary="Every formula cell computes a value."))
    return out
