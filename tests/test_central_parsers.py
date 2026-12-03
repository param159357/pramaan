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
