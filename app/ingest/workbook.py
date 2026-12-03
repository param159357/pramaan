"""xlsx reader: sheet profiling, header detection with quarantine, cell provenance.

No extraction layer — openpyxl read-only, cached values. Every value that leaves this
module carries its sheet and A1 cell.

Quarantine rule (PHASE0_AUDIT §4): the first quantity × rate pass produced four false
positives, all column-numbering rows (1 | 2 | 3 … 8) read as data. A table whose
header count does not reconcile with its data rows is quarantined, not guessed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import openpyxl
from openpyxl.utils import get_column_letter

from app.model.normalise import is_error, norm_text, parse_number, slug

# Controlled vocabulary for header detection. Word-bounded so 'to' never matches 'total'.
HEADER_VOCAB = [re.compile(p, re.I) for p in (
    r"\bsr\b", r"\bs\.?\s*no\b", r"\bsl\.?\s*no\b", r"\bindex\b", r"\bitem\b",
    r"\bchainage\b", r"\bch\.", r"\bfrom\b", r"\bto\b", r"\blength\b", r"\btcs\b",
    r"\brate\b", r"\bunit\b", r"\bamount\b", r"\bdescription\b", r"\bparticulars?\b",
    r"\bstructure\b", r"\bproposal\b", r"\bproposed\b", r"\bspan\b", r"\bwidth\b",
    r"\btype\b", r"\bremarks?\b", r"\bquantity\b", r"\bqty\b", r"\barea\b",
    r"\bvolume\b", r"\bterrain\b", r"\blane\b", r"\bdeck\b", r"\bskew\b", r"\bsize\b",
    r"\bnos?\.?\b", r"\bheight\b", r"\blocation\b", r"\bside\b", r"\blhs\b", r"\brhs\b",
    r"\bmedian\b", r"\bdrain\b", r"\bland use\b", r"\bslab\b", r"\bcost\b",
)]
TOTAL_RE = re.compile(r"(?i)^\s*(grand\s+|sub[- ]?)?total\b")
# A header may say 'Total Span Length (m)'; only a bare 'Total' / 'Total:' marks a totals row.
BARE_TOTAL_RE = re.compile(r"(?i)^\s*(grand\s+|sub[- ]?)?total\s*:?\s*$")
PAIR_RE = re.compile(r"(?i)^\s*(abs|mes|meas)\b[\.\-\s]*(?:of\s+)?(.*)$")

MAX_EMPTY_RUN = 2        # this many consecutive empty rows end a table
SIDE_GAP_COLS = 2        # cells beyond last header col + this are a separate side block
LEFT_ORPHAN_LIMIT = 0.20


@dataclass
class Cell:
    row: int
    col: int
    value: Any
    page: int | None = None                       # PDF page / pptx slide (1-based); None for xlsx
    bbox: tuple[float, float, float, float] | None = None

    @property
    def coord(self) -> str | None:
        """A1 coordinate for workbook cells; None for PDF/pptx cells (they carry page + bbox)."""
        if self.page is not None:
            return None
        return f"{get_column_letter(self.col)}{self.row}"

    @property
    def ref(self) -> str:
        return self.coord or f"p{self.page}:r{self.row}c{self.col}"


@dataclass
class Record:
    row_no: int
    kind: str                       # 'data' | 'total'
    group: str | None               # nearest section-label row above, if any
    cells: dict[str, Cell]          # header path → cell
    unmapped: list[Cell] = field(default_factory=list)


@dataclass
class SideItem:
    label: str
    label_cell: Cell
    value_cell: Cell
    unit: str | None


@dataclass
class Table:
    table_id: str
    sheet: str
    header_rows: list[int]
    headers: dict[int, str]         # col → header path
    records: list[Record] = field(default_factory=list)
    side: list[SideItem] = field(default_factory=list)
    status: str = "ok"
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def header_cols(self) -> list[int]:
        return sorted(self.headers)

    @property
    def data_records(self) -> list[Record]:
        return [r for r in self.records if r.kind == "data"]

    def first_last(self) -> tuple[int | None, int | None]:
        rows = [r.row_no for r in self.records]
        return (min(rows), max(rows)) if rows else (None, None)


@dataclass
class SheetProfile:
    sheet: str
    index: int
    max_row: int
    max_col: int
    n_cells: int = 0
    n_numeric: int = 0
    n_text: int = 0
    n_error: int = 0
    error_cells: list[dict] = field(default_factory=list)
    pair_kind: str | None = None
    pair_with: str | None = None
    tables: list[Table] = field(default_factory=list)


# ---------------------------------------------------------------------------

def read_rows(ws) -> dict[int, dict[int, Any]]:
    """Sparse {row: {col: value}} of non-empty cells. Row/col are 1-based."""
    out: dict[int, dict[int, Any]] = {}
    for r, row in enumerate(ws.iter_rows(values_only=True), 1):
        cells = {}
        for c, v in enumerate(row, 1):
            if v is None:
                continue
            if isinstance(v, str) and not v.strip():
                continue
            cells[c] = v
        if cells:
            out[r] = cells
    return out


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_typed_num(v: Any) -> bool:
    """A numeric cell, or a text cell holding one number with grouping / currency / unit ('13,14,636.22')."""
    return _is_num(v) or parse_number(v, decorated_only=True) is not None


def _vocab_hits(s: str) -> int:
    return sum(1 for p in HEADER_VOCAB if p.search(s))


def is_header_row(cells: dict[int, Any]) -> bool:
    strs = [norm_text(v) for v in cells.values() if isinstance(v, str) and not is_error(v)]
    nums = [v for v in cells.values() if _is_num(v)]
    if len(strs) < 2 or len(nums) > 1:
        return False
    if any(BARE_TOTAL_RE.match(s) for s in strs):
        return False
    hit_cells = sum(1 for s in strs if _vocab_hits(s) > 0)
    return hit_cells >= 2


def is_subheader_row(cells: dict[int, Any]) -> bool:
    if len(cells) < 2:
        return False
    if not all(isinstance(v, str) and not is_error(v) for v in cells.values()):
        return False
    return not any(BARE_TOTAL_RE.match(norm_text(v)) for v in cells.values())


def is_numbering_row(cells: dict[int, Any]) -> int:
    """Return n if the row is exactly 1, 2, … n (n ≥ 3) in column order, else 0."""
    vals = [cells[c] for c in sorted(cells)]
    if len(vals) < 3 or not all(_is_num(v) and float(v) == int(v) for v in vals):
        return 0
    ints = [int(v) for v in vals]
    return len(ints) if ints == list(range(1, len(ints) + 1)) else 0


def is_group_row(cells: dict[int, Any]) -> bool:
    return len(cells) == 1 and isinstance(next(iter(cells.values())), str)


def _header_path(parent: str | None, sub: str | None) -> str:
    parent = norm_text(parent) if parent else None
    sub = norm_text(sub) if sub else None
    if parent and sub:
        return f"{parent} / {sub}"
    return parent or sub or "?"


def detect_tables(sheet: str, rows: dict[int, dict[int, Any]], doc_id: str = "doc") -> list[Table]:
    tables: list[Table] = []
    row_nos = sorted(rows)
    i = 0
    n = 0
    while i < len(row_nos):
        r = row_nos[i]
        if not is_header_row(rows[r]):
            i += 1
            continue
        n += 1
        head = {c: v for c, v in rows[r].items() if isinstance(v, str)}  # numbers are never headers
        header_rows = [r]
        sub: dict[int, Any] = {}
        j = i + 1
        if j < len(row_nos) and row_nos[j] == r + 1 and is_subheader_row(rows[row_nos[j]]):
            sub = rows[row_nos[j]]
            header_rows.append(row_nos[j])
            j += 1
        cols = sorted(set(head) | set(sub))
        headers: dict[int, str] = {}
        for c in cols:
            parent_col = max((h for h in head if h <= c), default=None)
            parent = head.get(c) if c in head else (head[parent_col] if parent_col and c in sub else None)
            headers[c] = _header_path(parent, sub.get(c))
        # a repeated header ('RATE' in C and H of RA) would collide in a record's cells and the
        # later column would silently replace the earlier one; the repeat carries its column
        seen_h: set[str] = set()
        for c in sorted(headers):
            if headers[c] in seen_h:
                headers[c] = f"{headers[c]} [col {get_column_letter(c)}]"
            seen_h.add(headers[c])
        t = Table(table_id=f"{doc_id}:{sheet}:T{n}", sheet=sheet, header_rows=header_rows, headers=headers)
        j = _collect_records(t, rows, row_nos, j, header_rows[-1])
        _quarantine(t)
        tables.append(t)
        i = j
    return tables


def _collect_records(t: Table, rows, row_nos: list[int], j: int, last_header_row: int) -> int:
    hcols = t.header_cols
    first_h, last_h = hcols[0], hcols[-1]
    side_from = last_h + SIDE_GAP_COLS + 1
    group: str | None = None
    prev = last_header_row
    started = False
    left_orphans = 0
    in_table_cells = 0
    while j < len(row_nos):
        r = row_nos[j]
        gap = r - prev - 1
        if gap >= MAX_EMPTY_RUN and (started or gap > 3):
            break
        cells = rows[r]
        if is_header_row(cells):
            break
        prev = r
        j += 1
        main = {c: v for c, v in cells.items() if c < side_from}
        side = {c: v for c, v in cells.items() if c >= side_from}
        if side:
            t.side.extend(_harvest_side(r, side))
        if not main:
            continue
        nr = is_numbering_row(main)
        if nr:
            if nr == len(hcols):
                t.notes.append(f"column-numbering row skipped at row {r} (1…{nr} = {len(hcols)} header columns)")
            else:
                t.reasons.append(
                    f"column-numbering row at row {r} has {nr} columns but the header has {len(hcols)}")
            continue
        if is_group_row(main):
            group = norm_text(next(iter(main.values())))
            continue
        strs = [norm_text(v) for v in main.values() if isinstance(v, str)]
        kind = "total" if any(TOTAL_RE.match(s) for s in strs) else "data"
        rec = Record(row_no=r, kind=kind, group=group, cells={})
        for c, v in main.items():
            in_table_cells += 1
            if c < first_h:
                left_orphans += 1
                rec.unmapped.append(Cell(r, c, v))
                continue
            base = max(h for h in hcols if h <= c)
            name = t.headers[base] if c == base else f"{t.headers[base]} [+{c - base}]"
            rec.cells[name] = Cell(r, c, v)
        t.records.append(rec)
        started = True
    if in_table_cells and left_orphans / in_table_cells > LEFT_ORPHAN_LIMIT:
        t.reasons.append(
            f"{left_orphans} of {in_table_cells} data cells lie left of the first header column")
    return j


def _harvest_side(r: int, side: dict[int, Any]) -> list[SideItem]:
    """Label → value → optional unit, read left to right across a side block."""
    out: list[SideItem] = []
    cols = sorted(side)
    k = 0
    while k < len(cols):
        c = cols[k]
        v = side[c]
        if isinstance(v, str) and not is_error(v) and k + 1 < len(cols) and cols[k + 1] - c <= 2 \
                and _is_typed_num(side[cols[k + 1]]):
            vc = cols[k + 1]
            unit = None
            if k + 2 < len(cols) and cols[k + 2] - vc <= 2 and isinstance(side[cols[k + 2]], str):
                unit = norm_text(side[cols[k + 2]])
                k += 1
            out.append(SideItem(norm_text(v), Cell(r, c, v), Cell(r, vc, side[vc]), unit))
            k += 2
        else:
            k += 1
    return out


def _quarantine(t: Table) -> None:
    if len(t.header_cols) < 2:
        t.reasons.append("header has fewer than two columns")
    if not t.data_records:
        t.reasons.append("no data rows under the header")
    if t.reasons:
        t.status = "quarantined"


# ---------------------------------------------------------------------------

def pair_key(sheet: str) -> tuple[str, str] | None:
    m = PAIR_RE.match(sheet)
    if not m or not m.group(2).strip():
        return None
    kind = "Abs" if m.group(1).lower() == "abs" else "Mes"
    return kind, slug(m.group(2))


def pair_sheets(names: list[str]) -> dict[str, tuple[str, str]]:
    """{sheet: (kind, partner)} for Abs-*/Mes-* pairs. Exact key first, then unique prefix."""
    keyed = {n: pair_key(n) for n in names}
    abs_ = {n: k[1] for n, k in keyed.items() if k and k[0] == "Abs"}
    mes = {n: k[1] for n, k in keyed.items() if k and k[0] == "Mes"}
    out: dict[str, tuple[str, str]] = {}
    used: set[str] = set()
    for a, ka in abs_.items():
        exact = [m for m, km in mes.items() if km == ka and m not in used]
        cand = exact or [m for m, km in mes.items() if m not in used and (km.startswith(ka) or ka.startswith(km))]
        if len(cand) == 1:
            out[a] = ("Abs", cand[0])
            out[cand[0]] = ("Mes", a)
            used.add(cand[0])
    for n, k in keyed.items():
        if k and n not in out:
            out[n] = (k[0], None)
    return out


def profile_workbook(path: Path | str, doc_id: str = "doc",
                     detect: bool = True) -> tuple[list[SheetProfile], dict[str, dict[int, dict[int, Any]]]]:
    """Profile every sheet. Returns profiles and the sparse rows of every sheet."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        pairs = pair_sheets(wb.sheetnames)
        profiles: list[SheetProfile] = []
        all_rows: dict[str, dict[int, dict[int, Any]]] = {}
        for idx, name in enumerate(wb.sheetnames):
            ws = wb[name]
            rows = read_rows(ws)
            all_rows[name] = rows
            p = SheetProfile(sheet=name, index=idx, max_row=ws.max_row or 0, max_col=ws.max_column or 0)
            for r, cells in rows.items():
                for c, v in cells.items():
                    p.n_cells += 1
                    if is_error(v):
                        p.n_error += 1
                        if len(p.error_cells) < 500:
                            p.error_cells.append({"cell": Cell(r, c, v).coord, "value": str(v).strip()})
                    elif _is_num(v):
                        p.n_numeric += 1
                    elif isinstance(v, str):
                        p.n_text += 1
            if name in pairs:
                p.pair_kind, p.pair_with = pairs[name]
            if detect:
                p.tables = detect_tables(name, rows, doc_id)
            profiles.append(p)
        return profiles, all_rows
    finally:
        wb.close()


def iter_table_cells(t: Table) -> Iterator[tuple[Record, str, Cell]]:
    for rec in t.records:
        for name, cell in rec.cells.items():
            yield rec, name, cell
