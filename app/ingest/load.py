"""Adapters: detected tables → source records → assertions.

Workbook sheets are matched by name (SPECS). PDF and pptx tables are matched by their
headers (TABLE_SPECS), so a TCS table is recognised in whichever document carries it.
Adapters are declarative; the walking code is shared.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app import config
from app.ingest.workbook import Cell, Record, SheetProfile, Table
from app.model.normalise import (family_of, is_error, norm_structure_type, norm_text, norm_value,
                                 parse_chainage, slug)


@dataclass
class SheetSpec:
    sheet: str
    mode: str                               # 'interval' | 'point' | 'keyed'
    entity_type: str | None = None          # default entity type
    section: str | None = None
    primary_table: str | None = None        # regex a header in the primary table must match
    from_col: str | None = None
    to_col: str | None = None
    ch_col: list[str] = field(default_factory=list)       # regexes, first match wins
    type_cols: list[str] = field(default_factory=list)    # regexes for the structure-type column
    id_cols: list[str] = field(default_factory=list)      # regexes for keyed local id parts
    side_entity: str | None = None          # entity type for side-block label/value pairs
    require_ch: bool = False                # point mode: skip rows with no chainage (e.g. tangents)
    signature: list[str] = field(default_factory=list)    # header regexes that identify the sheet by content


STRUCTURE_TYPE_COLS = [r"^Proposed Type of structure$", r"^Structure$", r"^Type of structure$"]
STRUCTURE_CH_COLS = [r"^Design Chainage$", r"^Chainage$"]

SPECS: dict[str, SheetSpec] = {s.sheet: s for s in [
    SheetSpec("TCS Schedule", "interval", "TCS_SEGMENT", section="MCW",
              primary_table=r"/ From$", from_col=r"/ From$", to_col=r"/ To$"),
    SheetSpec("MCW VOL", "point", "EARTHWORK_STATION", section="MCW",
              ch_col=[r"^Chainage$"], side_entity="SHEET_TOTAL"),
    # Item number alone is the identity: it is what the Abs-* sheets cite.
    SheetSpec("RA", "keyed", "RATE_ITEM", id_cols=[r"^ITEM NO$"],
              signature=[r"(?i)^ITEM NO$", r"(?i)^ITEM$", r"(?i)^RATE$", r"(?i)^UNIT$"]),
    SheetSpec("RECAP (HAM)", "keyed", "COST_LINE", id_cols=[r"^Sr\. No\.$", r"^Description$"]),
    SheetSpec("RECAP (EPC)", "keyed", "COST_LINE", id_cols=[r"^Sr\. No\.$", r"^Description$"]),
    # Curve Report: one row per curve sub-entity; the PI station is the curve's chainage.
    # Tangent rows have no PI and are not curves.
    SheetSpec("HCR Data", "point", "HORIZONTAL_CURVE", ch_col=[r"^PI Station$"], require_ch=True),
    # Vertical profile: one PVI per row. 'VCR DATA' carries the minimum K per curve, 'VCR' the
    # sight distance followed; both resolve to the same PVI entity (same type, same chainage).
    SheetSpec("VCR DATA", "point", "PVI", ch_col=[r"^PVI Station$"], require_ch=True),
    SheetSpec("VCR", "point", "PVI", ch_col=[r"^PVI Station$"], require_ch=True),
    *[SheetSpec(name, "point", "STRUCTURE", ch_col=STRUCTURE_CH_COLS, type_cols=STRUCTURE_TYPE_COLS)
      for name in ("Minor Bridge", "Minor Bridge (2)", "Major Bridge", "Culvert", "CD Works",
                   "Bridge", "Grade Separator", "Grade Seperator")],
]}

# header path (regex) → canonical attribute. Unmapped headers fall back to slug(header).
ATTR_MAP: list[tuple[re.Pattern, str]] = [(re.compile(p, re.I), a) for p, a in [
    (r"^Sr\. ?No\.?$|^Sl\. ?No\.?$", "sr_no"),
    (r"^Length \(m\)$", "length_m"),
    (r"^Length \(Km\)$", "length_km"),
    (r"^TCS\s+No\.?$|^TCS$", "tcs_code"),
    (r"^Existing Chainage$", "existing_chainage"),
    (r"^Existing Chainage \[\+1\]$", "existing_reverse_chainage"),
    (r"^Design Chainage$|^Chainage$", "design_chainage"),
    (r"^Design Chainage \[\+1\]$|^Reverse Chainage$", "design_reverse_chainage"),
    (r"existing chainage.*/ From$", "existing_ch_from"),
    (r"existing chainage.*/ To$", "existing_ch_to"),
    (r"chainage.*/ From$", "ch_from"),
    (r"chainage.*/ To$", "ch_to"),
    (r"^Terrain Classification$", "terrain"),
    (r"^Terrain Classification \[\+1\]$", "land_use"),
    (r"^Proposed Type of structure$", "proposed_structure_type"),
    (r"^Type of structure$", "existing_structure_type"),
    (r"^Structure$", "structure_type"),
    (r"^Amount \(Rs\.\)$|^Amount$", "amount_rs"),
    (r"^Amount \((?:Rs\.? )?Cr\.?\)$", "amount_cr"),
    (r"^Description$", "description"),
    (r"^ITEM NO$", "item_no"), (r"^ITEM$", "item"), (r"^RATE$", "rate"), (r"^UNIT$", "unit"),
    (r"^RATE \[col H\]$", "rate_alt"),
    # Curve Report columns under the names other exports give them
    (r"^(?:curve\s+)?radius(?:\s+of\s+curve)?\s*(?:\((?:m|metres?)\))?$|^R\s*\(m\)$", "radius"),
    (r"^design\s*speed\s*(?:\(km/?h\)|\(kmph\))?$|^V\s*\(km/?h\)$", "design_speed"),
]]

EXISTING_ATTRS = {"existing_chainage", "existing_reverse_chainage", "existing_ch_from", "existing_ch_to"}
DESIGN_CH_ATTRS = {"design_chainage", "design_reverse_chainage", "ch_from", "ch_to"}
UNIT_RE = re.compile(r"\(([^()]*?)\)\s*$")


def canonical_attr(header: str, seen: dict[str, int]) -> str:
    for pat, a in ATTR_MAP:
        if pat.search(header):
            name = a
            break
    else:
        name = slug(header)
    # repeated headers ('RATE' twice in RA, 'Diff' twice in RECAP) stay distinct
    k = seen.get(name, 0)
    seen[name] = k + 1
    return name if k == 0 else f"{name}_{k + 1}"


def unit_of(header: str) -> str | None:
    m = UNIT_RE.search(header.split(" [+")[0])
    return norm_text(m.group(1)) if m else None


@dataclass
class SourceRecord:
    """One row (or one side item) — the unit that entity resolution operates on."""
    record_id: str
    kind: str                     # 'row' | 'side' | 'total'
    table_id: str
    sheet: str | None             # workbook sheet; None for PDF/pptx (cells carry page + bbox)
    row_no: int
    entity_type: str
    section: str | None
    datum: str | None
    ch_from: int | None
    ch_to: int | None
    local_id: str | None
    label: str | None
    converted: bool = False
    assertions: list[dict] = field(default_factory=list)
    extractor: str = "xlsx"
    confidence: float = 1.0

    @property
    def family(self) -> str:
        return family_of(self.entity_type)


def _where(t: Table) -> str:
    """Human location of a table: the sheet name, or 'p14:T2' / 's26:T1' for PDF / pptx."""
    return t.sheet or t.table_id.split(":", 1)[1]


def _pos_id(doc_id: str, t: Table, row_no: int) -> str:
    """A row's position as its identity of last resort — scoped to its document. Unscoped, row 2 of
    'p59:T1' in the Pavement Design Report and row 2 of 'p59:T1' in Schedule B were one entity and
    their lengths were compared (380 vs 850)."""
    return f"{doc_id}/{_where(t)} r{row_no}"


def _find_col(t: Table, patterns: list[str]) -> str | None:
    names = list(t.headers.values())
    for p in patterns:
        rx = re.compile(p, re.I)
        for n in names:
            if rx.search(n):
                return n
    return None


def _assertion(case_id: str, doc_id: str, rec: SourceRecord, attribute: str, cell: Cell,
               header: str | None, datum: str | None, value_norm: Any = None,
               unit: str | None = None) -> dict:
    raw = cell.value
    vn = value_norm if value_norm is not None else (None if is_error(raw) else norm_value(raw))
    return dict(
        case_id=case_id, entity_type=rec.entity_type, alignment=config.DEFAULT_ALIGNMENT,
        section=rec.section, datum=datum, ch_from_m=rec.ch_from, ch_to_m=rec.ch_to,
        attribute=attribute, value_raw=None if raw is None else str(raw), value_norm=vn,
        unit=unit if unit is not None else (unit_of(header) if header else None),
        doc_id=doc_id, page_no=cell.page, sheet=rec.sheet, cell=cell.coord,
        table_id=rec.table_id, row_no=cell.row,
        bbox=None if cell.bbox is None else json.dumps([round(x, 1) for x in cell.bbox]),
        extractor=rec.extractor, confidence=rec.confidence, record_id=rec.record_id,
    )


def _row_attrs(case_id: str, doc_id: str, rec: SourceRecord, r: Record) -> None:
    seen: dict[str, int] = {}
    for header, cell in r.cells.items():
        attr = canonical_attr(header, seen)
        if attr in EXISTING_ATTRS:
            ch = parse_chainage(cell.value)
            rec.assertions.append(_assertion(case_id, doc_id, rec, attr, cell, header,
                                             config.DATUM_EXISTING,
                                             value_norm=None if ch is None else str(ch), unit="m"))
        elif attr in DESIGN_CH_ATTRS:
            ch = parse_chainage(cell.value)
            rec.assertions.append(_assertion(case_id, doc_id, rec, attr, cell, header,
                                             config.DATUM_DESIGN,
                                             value_norm=None if ch is None else str(ch), unit="m"))
        else:
            rec.assertions.append(_assertion(case_id, doc_id, rec, attr, cell, header, rec.datum))
    if r.group:
        # the section label is context, carried with provenance of the row itself
        first = next(iter(r.cells.values()), None)
        if first is not None:
            rec.assertions.append(_assertion(case_id, doc_id, rec, "group", first, None, rec.datum,
                                             value_norm=r.group, unit=None) | {"value_raw": r.group})


def _first_text(r: Record) -> str | None:
    for c in sorted(r.cells.values(), key=lambda c: c.col):
        if isinstance(c.value, str) and not is_error(c.value):
            return norm_text(c.value)
    return None


def records_from_sheet(case_id: str, doc_id: str, prof: SheetProfile, spec: SheetSpec) -> list[SourceRecord]:
    out: list[SourceRecord] = []
    primary_done = False
    for ti, t in enumerate(prof.tables, 1):
        if t.status != "ok":
            continue
        is_primary = (not primary_done) and (
            spec.primary_table is None or any(re.search(spec.primary_table, h) for h in t.headers.values()))
        if spec.mode == "keyed" and not primary_done:
            is_primary = True
        if is_primary:
            primary_done = spec.mode != "point" or spec.entity_type != "STRUCTURE"
            out.extend(_primary_records(case_id, doc_id, t, spec))
        else:
            out.extend(_summary_records(case_id, doc_id, t, spec, ti))
        if spec.side_entity:
            out.extend(_side_records(case_id, doc_id, t, spec))
    return out


def _primary_records(case_id: str, doc_id: str, t: Table, spec: SheetSpec) -> list[SourceRecord]:
    out: list[SourceRecord] = []
    ch_col = _find_col(t, spec.ch_col) if spec.ch_col else None
    from_col = _find_col(t, [spec.from_col]) if spec.from_col else None
    to_col = _find_col(t, [spec.to_col]) if spec.to_col else None
    type_cols = [c for c in (_find_col(t, [p]) for p in spec.type_cols) if c]
    id_cols = [c for c in (_find_col(t, [p]) for p in spec.id_cols) if c]
    for r in t.records:
        rid = f"{t.table_id}:r{r.row_no}"
        if r.kind == "total":
            rec = SourceRecord(rid, "total", t.table_id, t.sheet, r.row_no, "TABLE_TOTAL", spec.section,
                               None, None, None, f"{t.table_id}:r{r.row_no}", _first_text(r))
            _row_attrs(case_id, doc_id, rec, r)
            if spec.entity_type == "COST_LINE":   # a cost abstract's totals are cost lines in their own right
                rec.entity_type = spec.entity_type
                rec.local_id = _cost_line_id(t, r, id_cols) or rec.local_id
                for a in rec.assertions:
                    a["entity_type"] = rec.entity_type
            out.append(rec)
            continue
        etype = spec.entity_type or "ROW"
        datum = None
        ch_from = ch_to = None
        local_id = None
        label = None
        if spec.mode == "interval":
            ch_from = parse_chainage(r.cells[from_col].value) if from_col in r.cells else None
            ch_to = parse_chainage(r.cells[to_col].value) if to_col in r.cells else None
            datum = config.DATUM_DESIGN
            tcs = r.cells.get(_find_col(t, [r"^TCS\s+No\.?$"]) or "")
            label = norm_value(tcs.value) if tcs else None
            if ch_from is None or ch_to is None:
                local_id = _pos_id(doc_id, t, r.row_no)
        elif spec.mode == "point":
            datum = config.DATUM_DESIGN
            ch_from = parse_chainage(r.cells[ch_col].value) if ch_col in r.cells else None
            ch_to = ch_from
            if spec.entity_type == "STRUCTURE":
                # Proposed type first; fall back per row to the next type column, then the group label.
                etype, label = None, r.group
                for tc in type_cols:
                    raw = r.cells[tc].value if tc in r.cells else None
                    code = norm_structure_type(raw)
                    if code:
                        etype, label = code, norm_text(raw)
                        break
                etype = etype or norm_structure_type(r.group) or "STRUCTURE_UNKNOWN"
            if ch_from is None:
                local_id = _pos_id(doc_id, t, r.row_no)
        else:  # keyed
            if spec.entity_type == "COST_LINE":
                local_id = _cost_line_id(t, r, id_cols) or _pos_id(doc_id, t, r.row_no)
            else:
                local_id = _keyed_id(r, id_cols) or _pos_id(doc_id, t, r.row_no)
            label = _first_text(r)
        if spec.mode == "point" and spec.require_ch and ch_from is None:
            continue
        if spec.mode != "keyed" and ch_from is None and not any(
                not is_error(c.value) for c in r.cells.values()):
            continue
        rec = SourceRecord(rid, "row", t.table_id, t.sheet, r.row_no, etype, spec.section,
                           datum, ch_from, ch_to, local_id, label)
        _row_attrs(case_id, doc_id, rec, r)
        out.append(rec)
    return out


def _cost_line_id(t: Table, r: Record, id_cols: list[str]) -> str | None:
    """A cost line belongs to its abstract: 'Total Project Cost' in RECAP (HAM), RECAP (EPC) and
    the PATSC deck are three statements to reconcile (P-08), not one entity."""
    k = _keyed_id(r, id_cols)
    return f"{_where(t)}/{k}" if k else None


def _keyed_id(r: Record, id_cols: list[str]) -> str | None:
    parts = []
    for c in id_cols:
        if c in r.cells and not is_error(r.cells[c].value):
            parts.append(norm_value(r.cells[c].value))
    if not parts:
        return None
    return " ".join(p for p in parts if p)


def _summary_records(case_id: str, doc_id: str, t: Table, spec: SheetSpec, ti: int) -> list[SourceRecord]:
    out = []
    for r in t.records:
        label = _first_text(r) or f"r{r.row_no}"
        kind = "total" if r.kind == "total" else "row"
        etype = "TABLE_TOTAL" if kind == "total" else "SUMMARY_ROW"
        rec = SourceRecord(f"{t.table_id}:r{r.row_no}", kind, t.table_id, t.sheet, r.row_no, etype,
                           spec.section, None, None, None, f"{_where(t)}/T{ti}/{label}", label)
        _row_attrs(case_id, doc_id, rec, r)
        out.append(rec)
    return out


def _side_records(case_id: str, doc_id: str, t: Table, spec: SheetSpec) -> list[SourceRecord]:
    out = []
    for s in t.side:
        rec = SourceRecord(f"{t.table_id}:side:{s.value_cell.coord}", "side", t.table_id + ":side", t.sheet,
                           s.value_cell.row, spec.side_entity, spec.section, None, None, None,
                           f"{_where(t)}/{s.label}", s.label)
        rec.assertions.append(_assertion(case_id, doc_id, rec, "label", s.label_cell, None, None))
        rec.assertions.append(_assertion(case_id, doc_id, rec, "value", s.value_cell, None, None, unit=s.unit))
        out.append(rec)
    return out


# ---- PDF / pptx tables: matched by header, not by sheet name ---------------------

TABLE_SPECS: list[tuple[list[str], SheetSpec]] = [
    # every regex must match some header of the table
    ([r"chainage.*/ From$", r"chainage.*/ To$", r"^TCS\s+No\.?$"],
     SheetSpec("*tcs*", "interval", "TCS_SEGMENT", section="MCW", from_col=r"chainage.*/ From$",
               to_col=r"chainage.*/ To$")),
    ([r"^Sr\.? ?No\.?$", r"^Description$", r"^Amount"],
     SheetSpec("*cost*", "keyed", "COST_LINE", id_cols=[r"^Sr\.? ?No\.?$", r"^Description$"])),
]
GENERIC_SPEC = SheetSpec("*generic*", "keyed", "TABLE_ROW", id_cols=[])


def spec_for_table(t: Table) -> SheetSpec:
    heads = list(t.headers.values())
    for pats, spec in TABLE_SPECS:
        if all(any(re.search(p, h, re.I) for h in heads) for p in pats):
            return spec
    return GENERIC_SPEC


def records_from_tables(case_id: str, doc_id: str, tables: list[Table], extractor: str) -> list[SourceRecord]:
    """Records from PDF/pptx tables. Unverified rows (strategy-B cross-check failed) carry 0.85."""
    out: list[SourceRecord] = []
    for ti, t in enumerate(tables, 1):
        if t.status != "ok":
            continue
        spec = spec_for_table(t)
        ext = "pdf-text" if t.table_id.split(":")[-1].startswith("X") else extractor
        recs = _primary_records(case_id, doc_id, t, spec)
        verified = {r.row_no: getattr(r, "verified", True) for r in t.records}
        for rec in recs:
            rec.extractor = ext
            rec.confidence = 1.0 if verified.get(rec.row_no, True) else 0.85
            if spec is GENERIC_SPEC and rec.entity_type != "TABLE_TOTAL":
                rec.local_id = _pos_id(doc_id, t, rec.row_no)
            for a in rec.assertions:
                a["extractor"], a["confidence"] = rec.extractor, rec.confidence
        out.extend(recs)
    return out


def _by_signature(profiles: list[SheetProfile]) -> dict[str, SheetSpec]:
    """Sheets renamed away from their spec's name ('RA' → 'Rate Analysis'): a spec whose own sheet is absent is
    given to the one sheet whose first table carries every header in its signature. Two candidates: neither."""
    names = {p.sheet.strip() for p in profiles}
    out: dict[str, SheetSpec] = {}
    for spec in SPECS.values():
        if not spec.signature or spec.sheet.strip() in names:
            continue
        hits = [p for p in profiles if p.tables and not (SPECS.get(p.sheet) or SPECS.get(p.sheet.strip()))
                and all(any(re.search(rx, h) for h in p.tables[0].headers.values()) for rx in spec.signature)]
        if len(hits) == 1:
            out[hits[0].sheet] = spec
    return out


def load_records(case_id: str, doc_id: str, profiles: list[SheetProfile]) -> tuple[list[SourceRecord], list[str]]:
    recs: list[SourceRecord] = []
    loaded = []
    renamed = _by_signature(profiles)
    for p in profiles:
        spec = SPECS.get(p.sheet) or SPECS.get(p.sheet.strip()) or renamed.get(p.sheet)   # 'HCR Data ' has a trailing space
        if not spec:
            continue
        got = records_from_sheet(case_id, doc_id, p, spec)
        if got:
            loaded.append(p.sheet)
        recs.extend(got)
    return recs, loaded
