"""Measurement (Mes-*) and abstract (Abs-*) sheets → assertions.

The generic table detector cannot read a measurement sheet: the TCS code that identifies each
row sits in an unlabelled column between 'Description of Item' and 'Nos', and one header row
governs 17 BOQ items, each with its own blocks, length-sum rows, 'Total' and 'Say' rows. This
adapter reads that layout directly and keeps every value's sheet and cell.

  BOQ item      a numbered item ('S. No.' + description) and its Total / Say quantity
  block         consecutive TCS rows under one label ('Reconstruction of MCW', 'Subgrade', …)
  length sum    a bare number under the length column that closes a block (54,187.45)

Abstract sheets carry quantity, unit, reference (the RA item number), rate and amount per item.
Rates are never read from here for pricing — only to check that the abstract used the RA rate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ingest.load import SourceRecord, _assertion
from app.ingest.workbook import Cell
from app.model.normalise import is_error, norm_tcs, norm_text, parse_number

# Abs/Mes pairs the quantity engine reads. Mes-MCW(RE) generates every main-carriageway
# reconstruction quantity; its TCS length table is what R-13 reconciles.
MEASUREMENT_PAIRS = [("Abs-MCW(RE)", "Mes-MCW(RE)")]

MES_HEAD = {"s_no": r"^S\.?\s*No\.?$", "description": r"^Description", "nos": r"^Nos\.?$",
            "length": r"^Length", "width": r"^Width", "depth": r"^Depth", "quantity": r"^Quantity$",
            "unit": r"^Unit\.?$"}
ABS_HEAD = {"sr": r"^Sr\.?\s*No\.?$", "quantity": r"^Quantity$", "unit": r"^Unit\.?$",
            "reference": r"^Reference$", "description": r"^Description", "rate": r"^Rate$",
            "amount": r"^Amount$"}
TOTAL_RE = re.compile(r"(?i)^\s*total\s*$")
SAY_RE = re.compile(r"(?i)^\s*say\s*$")
LENGTH_NOTE_RE = re.compile(r"(?i)length|^total$")

Rows = dict[int, dict[int, Any]]


def _num(v: Any) -> float | None:
    """A numeric cell, or a number typed as text with a unit or grouping ('3800 m', '19,031.5')."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return parse_number(v, decorated_only=True)


def _text(v: Any) -> str | None:
    return norm_text(v) if isinstance(v, str) and not is_error(v) and v.strip() else None


def _find_header(rows: Rows, spec: dict[str, str]) -> tuple[int, dict[str, int]] | None:
    """First row in which every pattern of spec matches a text cell (first match per pattern)."""
    for r in sorted(rows)[:30]:
        cols: dict[str, int] = {}
        for c in sorted(rows[r]):
            t = _text(rows[r][c])
            if t is None:
                continue
            for k, p in spec.items():
                if k not in cols and re.search(p, t, re.I):
                    cols[k] = c
                    break
        if len(cols) == len(spec):
            return r, cols
    return None


@dataclass
class MRow:
    row: int
    code: str
    cells: dict[str, Cell]          # nos / length / width / depth / quantity / unit / code


@dataclass
class Block:
    index: int
    label: str | None
    length_note: str | None         # 'Total Length' | 'Net Length' | 'Total' as printed over the lengths
    label_cell: Cell | None
    rows: list[MRow] = field(default_factory=list)
    length_sum: Cell | None = None


@dataclass
class Item:
    s_no: int
    row: int
    cells: dict[str, Cell]          # s_no / description / total / total_unit / say / say_unit
    blocks: list[Block] = field(default_factory=list)
    inputs: list[MInput] = field(default_factory=list)


@dataclass
class MInput:
    """A non-TCS row with numbers inside an item: a quantity brought in from elsewhere
    ('Filling Qty  17,31,082.90'), a share applied to it, an addition or a deduction."""
    row: int
    label: str | None
    cells: dict[str, Cell]          # column name (nos / length / … / quantity, or colN) → numeric cell


def parse_measurement(sheet: str, rows: Rows) -> list[Item]:
    hit = _find_header(rows, MES_HEAD)
    if not hit:
        return []
    hr, col = hit
    items: list[Item] = []
    cur: Item | None = None
    label: tuple[str, Cell] | None = None
    note: str | None = None
    block: Block | None = None
    for r in sorted(x for x in rows if x > hr):
        cells = rows[r]
        sno = _num(cells.get(col["s_no"]))
        desc = _text(cells.get(col["description"]))
        if sno is not None and sno == int(sno) and desc:
            cur = Item(int(sno), r, {"s_no": Cell(r, col["s_no"], cells[col["s_no"]]),
                                     "description": Cell(r, col["description"], cells[col["description"]])})
            items.append(cur)
            label, note, block = None, None, None
            continue
        if cur is None:
            continue
        # TCS row: a TCS code in a text cell left of 'Nos'
        code_col = next((c for c in sorted(cells) if col["description"] <= c < col["nos"]
                         and norm_tcs(_text(cells[c]) or "")), None)
        if code_col is not None:
            if block is None:
                block = Block(len(cur.blocks) + 1, label[0] if label else None, note,
                              label[1] if label else None)
                cur.blocks.append(block)
            mc = {"code": Cell(r, code_col, cells[code_col])}
            for k in ("nos", "length", "width", "depth", "quantity", "unit"):
                if col[k] in cells:
                    mc[k] = Cell(r, col[k], cells[col[k]])
            block.rows.append(MRow(r, norm_tcs(cells[code_col]), mc))
            continue
        # length sum: a lone number under the length column right after a block
        if block is not None and set(cells) == {col["length"]} and _num(cells[col["length"]]) is not None:
            block.length_sum = Cell(r, col["length"], cells[col["length"]])
            block = None
            continue
        block = None
        marker = _text(cells.get(col["depth"]))
        qty = _num(cells.get(col["quantity"]))
        if marker and qty is not None and TOTAL_RE.match(marker) and "total" not in cur.cells:
            cur.cells["total"] = Cell(r, col["quantity"], cells[col["quantity"]])
            if col["unit"] in cells:
                cur.cells["total_unit"] = Cell(r, col["unit"], cells[col["unit"]])
            continue
        if marker and qty is not None and SAY_RE.match(marker) and "say" not in cur.cells:
            cur.cells["say"] = Cell(r, col["quantity"], cells[col["quantity"]])
            if col["unit"] in cells:
                cur.cells["say_unit"] = Cell(r, col["unit"], cells[col["unit"]])
            continue
        if marker and (TOTAL_RE.match(marker) or SAY_RE.match(marker)):
            continue    # a second Total / Say (the same quantity in another unit)
        # a label row opens the next block; a printed note over the length column qualifies it
        texts = [(c, _text(v)) for c, v in sorted(cells.items()) if _text(v)]
        nums = [v for v in cells.values() if _num(v) is not None]
        if nums:
            names = {c: k for k, c in col.items()}
            label_txt = next((t for c, t in texts if c < col["nos"]), None)
            cur.inputs.append(MInput(r, label_txt, {names.get(c, f"col{c}"): Cell(r, c, v)
                                                    for c, v in sorted(cells.items()) if _num(v) is not None}))
        if texts and not nums:
            lc = [(c, t) for c, t in texts if c < col["nos"]]
            nc = [t for c, t in texts if c == col["length"] and LENGTH_NOTE_RE.search(t)]
            if lc:
                label = (lc[-1][1], Cell(r, lc[-1][0], cells[lc[-1][0]]))
            note = nc[0] if nc else (None if lc else note)
    return items


@dataclass
class AbsItem:
    sr: int
    row: int
    cells: dict[str, Cell]


def parse_abstract(sheet: str, rows: Rows) -> list[AbsItem]:
    hit = _find_header(rows, ABS_HEAD)
    if not hit:
        return []
    hr, col = hit
    out = []
    for r in sorted(x for x in rows if x > hr):
        cells = rows[r]
        sr = _num(cells.get(col["sr"]))
        if sr is None or sr != int(sr) or _num(cells.get(col["quantity"])) is None:
            continue
        out.append(AbsItem(int(sr), r, {k: Cell(r, c, cells[c]) for k, c in col.items() if c in cells}))
    return out


# ---- records ----------------------------------------------------------------

def _rec(rid: str, table_id: str, sheet: str, row: int, etype: str, local_id: str, label: str | None) -> SourceRecord:
    return SourceRecord(rid, "row", table_id, sheet, row, etype, "MCW", None, None, None, local_id, label)


def _add(case_id: str, doc_id: str, rec: SourceRecord, attr: str, cell: Cell, unit: str | None = None,
         value_norm: Any = None) -> None:
    rec.assertions.append(_assertion(case_id, doc_id, rec, attr, cell, None, None, value_norm=value_norm, unit=unit))


def measurement_records(case_id: str, doc_id: str, sheet: str, items: list[Item]) -> list[SourceRecord]:
    tid = f"{doc_id}:{sheet}:MES"
    out: list[SourceRecord] = []
    for it in items:
        rec = _rec(f"{tid}:item{it.s_no}", tid, sheet, it.row, "MEASURE_ITEM", f"{sheet}/item {it.s_no}",
                   _text(it.cells["description"].value))
        _add(case_id, doc_id, rec, "boq_item", it.cells["s_no"])
        for k in ("description", "total", "say"):
            if k in it.cells:
                unit = _text(it.cells[f"{k}_unit"].value) if f"{k}_unit" in it.cells else None
                _add(case_id, doc_id, rec, k, it.cells[k], unit=unit)
        out.append(rec)
        for b in it.blocks:
            bid = f"{sheet}/item {it.s_no}/block {b.index}"
            for mr in b.rows:
                rr = _rec(f"{tid}:r{mr.row}", tid, sheet, mr.row, "MEASURE_ROW", f"{bid}/{mr.code}", mr.code)
                _add(case_id, doc_id, rr, "boq_item", it.cells["s_no"])
                _add(case_id, doc_id, rr, "block", mr.cells["code"], value_norm=str(b.index))
                rr.assertions[-1]["value_raw"] = b.label
                if b.length_note:
                    _add(case_id, doc_id, rr, "length_basis", mr.cells["code"], value_norm=b.length_note)
                    rr.assertions[-1]["value_raw"] = b.length_note
                _add(case_id, doc_id, rr, "tcs_code", mr.cells["code"])
                unit = _text(mr.cells["unit"].value) if "unit" in mr.cells else None
                for k, a, u in (("nos", "nos", None), ("length", "length_m", "m"), ("width", "width_m", "m"),
                                ("depth", "depth_m", "m"), ("quantity", "quantity", unit)):
                    if k in mr.cells:
                        _add(case_id, doc_id, rr, a, mr.cells[k], unit=u)
                out.append(rr)
            if b.length_sum is not None:
                rs = _rec(f"{tid}:r{b.length_sum.row}", tid, sheet, b.length_sum.row, "MEASURE_LENGTH_SUM",
                          f"{bid}/length sum", b.label)
                _add(case_id, doc_id, rs, "boq_item", it.cells["s_no"])
                _add(case_id, doc_id, rs, "block", b.length_sum, value_norm=str(b.index))
                _add(case_id, doc_id, rs, "length_m", b.length_sum, unit="m")
                out.append(rs)
        for mi in it.inputs:
            ri = _rec(f"{tid}:r{mi.row}", tid, sheet, mi.row, "MEASURE_INPUT", f"{sheet}/item {it.s_no}/r{mi.row}",
                      mi.label)
            _add(case_id, doc_id, ri, "boq_item", it.cells["s_no"])
            for k, c in mi.cells.items():
                _add(case_id, doc_id, ri, k if k in ("quantity", "nos") else
                     {"length": "length_m", "width": "width_m", "depth": "depth_m"}.get(k, k), c)
            out.append(ri)
    return out


def abstract_records(case_id: str, doc_id: str, sheet: str, items: list[AbsItem]) -> list[SourceRecord]:
    tid = f"{doc_id}:{sheet}:ABS"
    out = []
    for it in items:
        rec = _rec(f"{tid}:r{it.row}", tid, sheet, it.row, "BOQ_ITEM", f"{sheet}/{it.sr}",
                   _text(it.cells["description"].value) if "description" in it.cells else None)
        unit = _text(it.cells["unit"].value) if "unit" in it.cells else None
        for k, a, u in (("sr", "boq_item", None), ("quantity", "quantity", unit), ("unit", "unit", None),
                        ("reference", "reference", None), ("description", "description", None),
                        ("rate", "rate", None), ("amount", "amount_rs", "Rs")):
            if k in it.cells:
                _add(case_id, doc_id, rec, a, it.cells[k], unit=u)
        out.append(rec)
    return out


def load_measurements(case_id: str, doc_id: str, rows_by_sheet: dict[str, Rows]) -> tuple[list[SourceRecord], list[str]]:
    recs: list[SourceRecord] = []
    loaded: list[str] = []
    for abs_sheet, mes_sheet in MEASUREMENT_PAIRS:
        if mes_sheet in rows_by_sheet:
            got = measurement_records(case_id, doc_id, mes_sheet, parse_measurement(mes_sheet, rows_by_sheet[mes_sheet]))
            if got:
                loaded.append(mes_sheet)
                recs.extend(got)
        if abs_sheet in rows_by_sheet:
            got = abstract_records(case_id, doc_id, abs_sheet, parse_abstract(abs_sheet, rows_by_sheet[abs_sheet]))
            if got:
                loaded.append(abs_sheet)
                recs.extend(got)
    return recs, loaded


# ---- priced rows: every abstract-shaped sheet, for quantity × rate = amount (P-09) --------------

PRICED_HEAD = {"quantity": r"^(Quantity|QTY)\.?$", "rate": r"^Rate$", "amount": r"^Amount$"}


def is_column_numbering(cells: dict[int, Any]) -> bool:
    """1 | 2 | 3 … printed under a header — rising small integers from 1, gaps allowed
    ('1 2 3 4 5 7 8' in Abs-Furniture skips the 'Per' column). Phase 0 FP-1: never data."""
    vals = [cells[c] for c in sorted(cells)]
    if len(vals) < 3 or not all(_num(v) is not None and float(v) == int(v) for v in vals):
        return False
    ints = [int(v) for v in vals]
    return ints[0] == 1 and all(b > a for a, b in zip(ints, ints[1:])) and ints[-1] <= len(ints) + 3


def load_priced(case_id: str, doc_id: str, rows_by_sheet: dict[str, Rows]) -> tuple[list[SourceRecord], list[str]]:
    """A PRICED_ROW record for each row under a Quantity / Rate / Amount header whose three cells
    are all numbers. Rows with an error cell (#REF!) in those columns are counted, not priced."""
    recs: list[SourceRecord] = []
    loaded: list[str] = []
    for sheet in rows_by_sheet:
        rows = rows_by_sheet[sheet]
        hit = _find_header(rows, PRICED_HEAD)
        if not hit:
            continue
        hr, col = hit
        tid = f"{doc_id}:{sheet}:PRICED"
        n = 0
        for r in sorted(x for x in rows if x > hr):
            cells = rows[r]
            if is_column_numbering(cells):
                continue
            vals = {k: cells.get(c) for k, c in col.items()}
            if any(_num(v) is None for v in vals.values()):
                continue
            rec = SourceRecord(f"{tid}:r{r}", "row", tid, sheet, r, "PRICED_ROW", None, None, None, None,
                               f"{sheet}/r{r}", None)
            for k, a, u in (("quantity", "quantity", None), ("rate", "rate", "Rs"), ("amount", "amount_rs", "Rs")):
                _add(case_id, doc_id, rec, a, Cell(r, col[k], vals[k]), unit=u)
            recs.append(rec)
            n += 1
        if n:
            loaded.append(sheet)
    return recs, loaded
