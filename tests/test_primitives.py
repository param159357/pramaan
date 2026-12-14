"""Layer 1 — the primitives, and the regression tests for the three Phase 0 errors.

docs/TEST_AND_ANALYSIS.md §2, assert for assert. Where the protocol's pseudo-code names a column
or helper the schema spells differently, the helper below says so; the assertion is unchanged.

A regression test whose check does not exist in the code is reported as xfail "NOT_IMPLEMENTED",
never as a pass: "zero findings from a check that never ran" proves nothing.
"""
from __future__ import annotations

import json
import re
import sqlite3

import pytest

from tests.conftest import ROOT

from app.model.datum import DatumUnknown, to_design
from app.model.normalise import parse_chainage as ch

CASE_FILES = [
    "Cost Estimate - Road works (R4) (15.09.2026).xlsx",
    "TCS Schedule NH-753B (02-09-2026).pdf",
    "Schedule B (NH-753B).pdf",
]


# ---- chainage normalisation — must never guess ----------------------------------------------

def test_chainage_forms():
    assert ch("12+500") == 12500.0
    assert ch("12+500.00") == 12500.0
    assert ch("km 12.500") == 12500.0
    assert ch("Ch.12/500") == 12500.0
    assert ch("garbage") is None


# ---- datum — must raise, never silently pass through -----------------------------------------

def test_datum_anchors():
    assert to_design(118745, "EXISTING") == 116670      # +2,075
    assert to_design(175100, "EXISTING") == 172900      # +2,200


def test_datum_unknown_project_raises():
    with pytest.raises(DatumUnknown):
        to_design(500, "EXISTING", project="unseeded")


# ---- a real case for the provenance and regression tests ---------------------------------------

@pytest.fixture(scope="module")
def case(tmp_path_factory):
    from app import db
    from app.model import store
    paths = [ROOT / "samples" / f for f in CASE_FILES]
    if not all(p.exists() for p in paths):
        pytest.skip("sample documents not present (samples/ is gitignored)")
    dbp = tmp_path_factory.mktemp("primitives") / "pramaan.db"
    db.init_db(dbp)
    con = db.connect(dbp)
    case_id = store.create_case(con, "primitives", case_id="PRIM")
    for i, p in enumerate(paths):
        doc_id = store.add_document(con, case_id, p, p.name)
        store.ingest_document(con, case_id, doc_id, validate=(i == len(paths) - 1))
    return con, case_id


class DB:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def scalar(self, sql: str, *args):
        return self.con.execute(sql, args).fetchone()[0]


# ---- provenance — zero tolerance ----------------------------------------------------------------

def test_every_assertion_has_full_provenance(case):
    con, _ = case
    db = DB(con)
    # protocol: doc / page / extractor / confidence. The schema names them doc_id and page_no, and a
    # workbook value is located by sheet + cell instead of a page — so "page IS NULL" means
    # "neither a page nor a sheet cell".
    assert db.scalar("SELECT COUNT(*) FROM assertions WHERE doc_id IS NULL "
                     "OR (page_no IS NULL AND (sheet IS NULL OR cell IS NULL)) "
                     "OR extractor IS NULL OR confidence IS NULL") == 0
    assert db.scalar("SELECT COUNT(*) FROM assertions") > 0


# ---- the broken sheet must stay broken ----------------------------------------------------------

def codes_in_sheet(con, sheet: str) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT DISTINCT a.value_norm FROM assertions a JOIN documents d ON d.doc_id=a.doc_id"
        " WHERE d.kind='xlsx' AND a.sheet=? AND a.entity_type='TCS_SEGMENT' AND a.attribute='tcs_code'",
        (sheet,))}


def codes_in_issued_tcs_schedule_pdf(con) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT DISTINCT a.value_norm FROM assertions a JOIN documents d ON d.doc_id=a.doc_id"
        " WHERE d.filename LIKE 'TCS Schedule%' AND d.kind='pdf'"
        " AND a.entity_type='TCS_SEGMENT' AND a.attribute='tcs_code'")}


def test_broken_tcs_sheet_stays_broken(case):
    con, _ = case
    assert len(codes_in_sheet(con, "TCS Schedule")) == 8      # 19 means the wrong sheet
    assert len(codes_in_issued_tcs_schedule_pdf(con)) == 19


# ---- helpers for the regression tests ----------------------------------------------------------

def check_ran(con, case_id, check_id) -> bool:
    return con.execute("SELECT 1 FROM observations WHERE case_id=? AND check_id=? LIMIT 1",
                       (case_id, check_id)).fetchone() is not None


def count_findings(con, case_id, check_id, doc: str | None = None) -> int:
    sql = ("SELECT COUNT(*) FROM observations WHERE case_id=? AND check_id=? AND status='finding'")
    args = [case_id, check_id]
    if doc:
        sql += " AND (title LIKE ? OR evidence LIKE ?)"
        args += [f"%{doc}%", f"%{doc}%"]
    return con.execute(sql, args).fetchone()[0]


def find_finding(con, case_id, check_id):
    return con.execute("SELECT * FROM observations WHERE case_id=? AND check_id=? AND status='finding'",
                       (case_id, check_id)).fetchone()


def numbering_rows(con, sheet_like: str) -> list[tuple[str, int, str, str]]:
    """Every column-numbering row (1 | 2 | 3 … n) the workbook reader met in matching sheets:
    (table_id, row, table status, what the reader did with it)."""
    out = []
    for t in con.execute("SELECT table_id, status, notes, reasons FROM sheet_tables WHERE sheet LIKE ?",
                         (sheet_like,)):
        for text in json.loads(t["notes"] or "[]") + json.loads(t["reasons"] or "[]"):
            m = re.search(r"column-numbering row (?:skipped )?at row (\d+)", text)
            if m:
                out.append((t["table_id"], int(m.group(1)), t["status"], text))
    return out


def table_status(con, sheet_like: str, row: int) -> str:
    """The table status and the reader's own words about one row."""
    return " ; ".join(f"{st}: {text}" for _, r, st, text in numbering_rows(con, sheet_like) if r == row)


# ---- FP-1: column-numbering rows read as data ---------------------------------------------------
#   a quantity × rate check reported 4 mismatches; all were header rows '1 | 2 | 3 ... 8'

def test_fp1_numbering_rows_never_become_data(case):
    con, case_id = case
    # The protocol names RECAP, but neither RECAP sheet of the R4 workbook has a numbering row
    # (row 3 is the header, row 4 is item 1); PHASE0_AUDIT does not name the sheet. The rows exist in
    # Forest-LA, ABS Retaining. and Summ-Junction — so every sheet is checked, RECAP included.
    rows = numbering_rows(con, "%")
    assert rows, "no column-numbering row found in any sheet — the reader no longer sees them"
    for table_id, header_row_index, _, _ in rows:
        sheet = table_id.split(":")[1]
        status = table_status(con, sheet, header_row_index)
        # the protocol asserts "quarantined"; the reader either quarantines the table (count mismatch)
        # or skips the row with a note when 1…n equals the header columns. Either way: never data.
        assert "quarantined" in status or "column-numbering row skipped" in status, status
        assert con.execute("SELECT COUNT(*) FROM assertions WHERE sheet=? AND row_no=?",
                           (sheet, header_row_index)).fetchone()[0] == 0


def test_fp1_quantity_times_rate_zero_errors(case):
    con, case_id = case
    if not check_ran(con, case_id, "P-09"):
        pytest.xfail("NOT_IMPLEMENTED: no P-09 (quantity × rate = amount) check in the code")
    assert count_findings(con, case_id, "P-09") == 0          # expected: 128 rows, zero errors


# ---- FP-2: a value with no column identity ------------------------------------------------------
#   a vertical-clearance check reported 68 'violations' in Schedule B; all were culvert diameters

def test_fp2_no_vertical_clearance_findings_in_schedule_b(case):
    con, case_id = case
    if not check_ran(con, case_id, "vertical_clearance"):
        pytest.xfail("NOT_IMPLEMENTED: no vertical-clearance check in the code")
    assert count_findings(con, case_id, "vertical_clearance", doc="Schedule B") == 0


# ---- FN-3: the span parser that skipped the one wrong row ---------------------------------------
#   '3 x 35.35' on a single line was missed -- and that was the row that was wrong

def test_fn3_span_arithmetic_reads_the_106_06_row(case):
    # FN-3 was a reader failure: '3 x 35.35 106.06' on one line was never read. The row is read now (23 rows, the
    # 22 others plus this one). Adjudicated 08 Dec 2026: 106.06 is 3 × 25 m at 45° skew = 106.066 m (Cost Estimate
    # 'Bridge' sheet: 3 × 25, slab area 2,709.987 m² / 25.55 m deck) cut to 2 dp, as 35.35 is 35.355 — a rounding
    # artefact, so the row passes. A real gap on the same row is still a finding (tests/test_internal.py).
    con, case_id = case
    if not check_ran(con, case_id, "I-10"):
        pytest.xfail("NOT_IMPLEMENTED: no I-10 (span arithmetic) check in the code")
    assert find_finding(con, case_id, "I-10") is None
    row = con.execute("SELECT title FROM observations WHERE case_id=? AND check_id='I-10' AND status='pass'",
                      (case_id,)).fetchone()
    assert row is not None and "all 23 rows" in row[0]
