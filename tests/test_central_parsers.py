"""The central parsers (app/model/normalise.py) and the reader fixes the A2 format mutations led to.

Each case here is a format a consultant really types, and each one was traced from a missed A2 mutation
(docs/MUTATION.md) to the line of reader code that dropped it.
"""
from __future__ import annotations

import re
import sqlite3

import pytest

from app.drawings.hip import FIELD_RE, _key
from app.model.normalise import (CH_ROW, CH_TEXT, DATE_DMY, DATE_ORDINAL, nc, norm_value, parse_chainage,
                                 parse_number)
from app.validate.consistency import schedule_b_lvups
from app.validate.data import curve_report_gap
from app.validate.internal import span_ok, span_tables, unwrap_cells


@pytest.mark.parametrize("text, value", [
    ("Rs. 156.21", 156.21),           # X07, the R-06 bug
    ("₹ 1,811.39", 1811.39),
    ("13,14,636.22", 1314636.22),     # X08, Indian grouping
    ("1,314,636.22", 1314636.22),
    ("3800 m", 3800.0),               # X13, unit in the cell
    ("19,031.5 m", 19031.5),
    ("1900,00", 1900.0),              # X14, decimal comma
    ("-12.5", -12.5),
])
def test_parse_number_reads_typed_numbers(text, value):
    assert parse_number(text) == pytest.approx(value)


@pytest.mark.parametrize("text", ["2 x 12.775", "IRC:SP:84-2019", "116+670", "TCS-8A", "Viaduct", "12-04-2025", ""])
def test_parse_number_never_guesses(text):
    assert parse_number(text) is None


def test_norm_value_keeps_plain_numeric_text_and_converts_decorated():
    assert norm_value("1811.39") == "1811.39"           # plain text keeps its form
    assert norm_value("Rs. 156.21") == "156.21"
    assert norm_value("3800 m") == "3800"
    assert norm_value("2 x 12.775") == "2 x 12.775"


@pytest.mark.parametrize("text", ["136+320", "136 + 320", "Ch.136/320", "136/320", "136.320", "Km 136.320"])
def test_ch_row_reads_every_form_parse_chainage_reads(text):
    m = re.fullmatch(CH_ROW, text)
    assert m and int(m.group(1)) * 1000 + int(m.group(2)) == 136320
    assert parse_chainage(text if "." not in text or text.lower().startswith("km") else "km " + text) == 136320


def test_free_text_fragment_stays_strict():
    assert re.search(CH_TEXT, "136+320")
    assert not re.search(CH_TEXT, "a width of 136.320 m")       # a decimal is not a chainage in prose


def test_nc_keeps_group_count_zero():
    assert re.compile(nc(CH_ROW)).groups == 0 and re.compile(CH_ROW).groups == 2


def test_dates_share_one_pattern():
    assert re.search(DATE_DMY, "12-04-2025").groups() == ("12", "04", "2025")
    assert re.search(DATE_ORDINAL, "on 12th April 2025").groups() == ("12", "April", "2025")


def test_r09_reads_a_dotted_chainage_row():
    # X10: Schedule B §2.9.3 printed '136.320' — R-09's row pattern now comes from CH_ROW
    text = ("Light Vehicle Underpasses (LVUP)\n"
            "4 136.320 22.50 Yes 1 x 12 5.5 -\n"
            "2.9.4")
    rows = schedule_b_lvups(text)
    assert [r["ch"] for r in rows] == [136320]


def test_i10_joins_decimals_wrapped_onto_the_next_line():
    # X01: '151.' on the row, '50' alone on the line below
    page = ("Sr. Design Proposed Span Total\nNo Chainage (Km) Arrangement Proposed Length (m)\n"
            "2 133+700 5 x 30.00 151. Viaduct 2 x 12.775 - -\n50\n3 135+540 2 x 35.00 70.00 Stream\n")
    assert "151.50 Viaduct" in unwrap_cells(page)
    rows = span_tables(page)
    assert [m.group(6) for m in rows] == ["151.50", "70.00"]
    assert not span_ok(5, "30.00", "151.50")[0]


def test_i10_reads_a_headerless_continuation_page_only_after_a_span_table():
    # X05: one row pushed over the page break, header not repeated
    page = "National Highways Authority of India\n5 160+670 3 x 30.00 91.00 Stream 2 x 12.775 - -\n"
    assert span_tables(page) == []                          # alone, no header: not read
    assert [m.group(6) for m in span_tables(page, continued=True)] == ["91.00"]


def test_hip_labels_read_in_capitals():
    # X15: 'DESIGN SPEED (V) = 100 KM/H' in bold capitals
    m = FIELD_RE.search("DESIGN SPEED (V) = 100 KM/H")
    assert m and _key(m.group(1)) == "V" and m.group(2).startswith("100")


def test_curve_report_gap_says_which_gap():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE documents (doc_id, case_id, role, role_label, filename, status)")
    con.execute("CREATE TABLE assertions (case_id, entity_type, attribute, record_id)")
    assert curve_report_gap(con, "c") == "no Curve Report loaded"
    con.execute("INSERT INTO documents VALUES ('d', 'c', 'CURVE_REPORT', 'Curve Report', 'x.xlsx', 'loaded')")
    assert "not recognised" in curve_report_gap(con, "c")
    con.execute("INSERT INTO assertions VALUES ('c', 'HORIZONTAL_CURVE', 'radius', 'r1')")
    assert curve_report_gap(con, "c") is None


# ---- A2-fresh reader fixes (docs/MUTATION.md, 'A2-fresh'): formats the A2 fixes were not built from ---------

def test_numeric_dates_day_first():
    # Y15: '24/04/2026' read as the same date the words '24th April 2026' give
    from app.model.normalise import DATE_NUMERIC, date_text
    for s in ("24/04/2026", "24.04.2026", "24-04-2026"):
        assert date_text(*re.fullmatch(DATE_NUMERIC, s).groups()) == "24 April 2026"
    assert date_text("24", "13", "2026") is None                   # no 13th month: not a date
    assert date_text("24", "April", "2026") == "24 April 2026"


def test_i19_reads_a_date_in_figures():
    from app.validate.internal import DATE_TXT
    m = DATE_TXT.search("The axle load survey was carried out over a 24-hour period on 24/04/2026, and")
    assert m and m.groups()[3:] == ("24", "04", "2026")


def test_from_and_to_stacked_in_one_cell_are_split():
    # Y02: From and To printed on two lines of one cell; the To cell empty
    from app.ingest.pdf import _split_from_to
    from app.ingest.workbook import Cell, Record
    headers = {1: "Sr. No.", 2: "Chainage (km) / From", 3: "Chainage (km) / To", 4: "Length (m)"}
    rec = Record(row_no=3, kind="data", group=None, cells={
        "Sr. No.": Cell(3, 1, "3", 14), "Chainage (km) / From": Cell(3, 2, "118+850 119+210", 14),
        "Length (m)": Cell(3, 4, "350", 14)})
    _split_from_to(rec, headers)
    assert rec.cells["Chainage (km) / From"].value == "118+850" and rec.cells["Chainage (km) / To"].value == "119+210"
    rec2 = Record(row_no=4, kind="data", group=None, cells={         # a To already there: nothing moves
        "Chainage (km) / From": Cell(4, 2, "119+200 119+570", 14), "Chainage (km) / To": Cell(4, 3, "119+570", 14)})
    _split_from_to(rec2, headers)
    assert rec2.cells["Chainage (km) / From"].value == "119+200 119+570"


def test_hip_label_and_value_with_a_gap_are_one_field():
    # Y10: 'e(%) =' and '9.0' set as two spans on one (rotated) line
    from app.drawings.hip import join_split_fields
    from app.drawings.vector import Span
    label = Span("e(%) =", (584.0, 491.7, 588.5, 505.0), (0, 1), 4.4)
    value = Span("9.0", (584.0, 521.0, 588.5, 527.8), (0, 1), 4.4)
    other = Span("9.0", (600.0, 521.0, 604.5, 527.8), (0, 1), 4.4)          # another line: not joined
    got = join_split_fields([label, other, value])
    assert [s.text for s in got] == ["e(%) = 9.0", "9.0"]
    far = Span("9.0", (584.0, 560.0, 588.5, 566.8), (0, 1), 4.4)             # 55 pt past: not its value
    assert [s.text for s in join_split_fields([label, far])] == ["e(%) =", "9.0"]


def test_renamed_rate_analysis_sheet_found_by_its_headers():
    # Y11: 'RA' renamed 'Rate Analysis'
    from app.ingest.load import _by_signature
    from app.ingest.workbook import SheetProfile, Table
    t = Table(table_id="c:Rate Analysis:T1", sheet="Rate Analysis", header_rows=[2],
              headers={1: "ITEM NO", 2: "ITEM", 3: "RATE", 4: "UNIT", 8: "RATE [+1]"})
    p = SheetProfile(sheet="Rate Analysis", index=4, max_row=172, max_col=8, tables=[t])
    assert {k: v.sheet for k, v in _by_signature([p]).items()} == {"Rate Analysis": "RA"}
    q = SheetProfile(sheet="RA", index=4, max_row=172, max_col=8, tables=[t])      # its own name present: no rename
    assert _by_signature([p, q]) == {}
