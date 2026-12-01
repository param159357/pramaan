"""Workbook reader on synthetic sheets: header detection, quarantine, side blocks, provenance."""
import openpyxl
import pytest

from app.ingest.workbook import detect_tables, is_numbering_row, pair_sheets, profile_workbook


def rows_of(grid: list[list]) -> dict:
    out = {}
    for r, row in enumerate(grid, 1):
        cells = {c: v for c, v in enumerate(row, 1) if v not in (None, "")}
        if cells:
            out[r] = cells
    return out


def test_numbering_row_matching_header_is_skipped_not_read_as_data():
    grid = [
        ["Abstract of cost"],
        ["Sr. No.", "Item", "Description", "Unit", "Quantity", "Rate", "Amount", "Remarks"],
        [1, 2, 3, 4, 5, 6, 7, 8],
        [1, "3.16", "Embankment", "Cum", 100, 148.77, 14877, None],
        [2, "3.18", "Subgrade", "Cum", 10, 168.24, 1682.4, None],
    ]
    [t] = detect_tables("Abs-X", rows_of(grid))
    assert t.status == "ok"
    assert [r.row_no for r in t.data_records] == [4, 5]
    assert any("column-numbering row skipped at row 3" in n for n in t.notes)


def test_numbering_row_that_does_not_reconcile_quarantines_the_table():
    grid = [
        ["Sr. No.", "Item", "Description", "Unit", "Quantity", "Rate", "Amount", "Remarks"],
        [1, 2, 3, 4, 5, 6],
        [1, "3.16", "Embankment", "Cum", 100, 148.77, 14877, None],
    ]
    [t] = detect_tables("Abs-Y", rows_of(grid))
    assert t.status == "quarantined"
    assert "6 columns but the header has 8" in t.reasons[0]


def test_is_numbering_row():
    assert is_numbering_row({1: 1, 2: 2, 3: 3}) == 3
    assert is_numbering_row({1: 1, 2: 2}) == 0
    assert is_numbering_row({1: 1, 2: 3, 3: 4}) == 0
    assert is_numbering_row({1: 1, 2: "2", 3: 3}) == 0


def test_header_starting_with_total_is_still_a_header():
    grid = [
        ["Sr. No.", "Design Chainage", "Proposed Type of structure", "Total Span Length (m)"],
        [1, 141400, "Flyover", 390],
        ["Total", None, None, 390],
    ]
    [t] = detect_tables("GS", rows_of(grid))
    assert t.status == "ok"
    assert [r.kind for r in t.records] == ["data", "total"]


def test_two_row_header_builds_paths_and_extra_columns_keep_their_band():
    grid = [
        ["Sr. No.", "Chainage (km)", None, "Length (m)", "TCS No.", "Terrain Classification", None],
        [None, "From", "To"],
        [],
        [1, 136100, 138100, 2000, "TCS-1", "Plain", "Open Country"],
    ]
    [t] = detect_tables("TCS", rows_of(grid))
    rec = t.data_records[0]
    assert rec.cells["Chainage (km) / From"].value == 136100
    assert rec.cells["Chainage (km) / To"].value == 138100
    assert rec.cells["Terrain Classification [+1]"].value == "Open Country"
    assert rec.cells["Chainage (km) / From"].coord == "B4"


def test_side_block_is_harvested_and_does_not_disturb_the_table():
    # MCW VOL layout: two unlabelled pairs of totals beside the station table.
    grid = [
        ["Index", "Chainage", "Cut Area (Sq.m.)"],
        [1, 116680, 0.39, None, None, None, "Total Cut", 1252034.5, "Cum"],
        [2, 116690, 0.0, None, None, None, "Total Fill", 1731082.9, "Cum"],
        [3, 116700, 0.17],
        [4, 116710, 0.0, None, None, None, "Total Cut", 961840.6, "Cum"],
    ]
    [t] = detect_tables("VOL", rows_of(grid))
    assert t.status == "ok" and len(t.data_records) == 4
    assert all(len(r.cells) == 3 for r in t.data_records)
    assert [(s.label, s.value_cell.coord, s.unit) for s in t.side] == [
        ("Total Cut", "H2", "Cum"), ("Total Fill", "H3", "Cum"), ("Total Cut", "H5", "Cum")]


def test_group_rows_become_context():
    grid = [
        ["Sr. No.", "Type of structure", "Design Chainage"],
        ["Pipe Culvert"],
        [1, "Pipe Culvert", 117020],
        ["Box Culvert"],
        [2, None, 117300],
    ]
    [t] = detect_tables("Culvert", rows_of(grid))
    assert [r.group for r in t.data_records] == ["Pipe Culvert", "Box Culvert"]


def test_pairing_abs_mes():
    p = pair_sheets(["Abs-MCW(Wid)", "Mes-MCW(Wid)", "ABS Toe Wall", "MES Toe Wall",
                     "ABS. OF FURNITURE", "MEAS. OF FURNITURE", "RA"])
    assert p["Abs-MCW(Wid)"] == ("Abs", "Mes-MCW(Wid)")
    assert p["MES Toe Wall"] == ("Mes", "ABS Toe Wall")
    assert p["ABS. OF FURNITURE"] == ("Abs", "MEAS. OF FURNITURE")
    assert "RA" not in p


def test_profile_records_error_cells_with_coordinates(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["Sr. No.", "Item", "Amount"])
    ws.append([1, "x", "#REF!"])
    path = tmp_path / "t.xlsx"
    wb.save(path)
    profiles, _ = profile_workbook(path)
    assert profiles[0].n_error == 1
    assert profiles[0].error_cells == [{"cell": "C2", "value": "#REF!"}]
