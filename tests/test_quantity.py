"""The quantity engine on synthetic sheets: no sample files needed."""
from app.ingest.measurement import parse_abstract, parse_measurement
from app.ingest.workbook import detect_tables
from app.quantity import exposure as X
from app.quantity.derive import Block, CodeCmp, Item, MRow, Schedule, compare_blocks
from app.validate.quantity import _items

HEAD = {1: "S. No.", 2: "Description of Item ", 5: "Nos", 6: "Length in m", 7: "Width in m", 8: "Depth in m",
        9: "Quantity", 10: "Unit"}


def sheet():
    return {
        6: HEAD,
        8: {1: 1, 2: "Clearing and grubbing road land"},
        9: {2: "Reconstruction of MCW", 6: "Total Length"},
        10: {3: "TCS-1", 5: 2, 6: 900.0, 7: 5, 9: 9000, 10: "Sqm"},
        11: {3: "TCS-2", 5: 2, 6: 500.0, 7: 6, 9: 6000, 10: "Sqm"},
        12: {6: 1400.0},
        13: {8: "Total", 9: 15000, 10: "Sqm"},
        14: {8: "Total", 9: 1.5, 10: "Hectare"},
        15: {8: "Say", 9: 1.5, 10: "Hectare"},
        17: {1: 2, 2: "Excavation in soil"},
        18: {6: 0.45, 8: 2000.0, 9: 900.0, 10: "Cum"},
        19: {3: "Earthen Drain"},
        20: {3: "TCS-1", 5: 2, 6: 405.0, 7: 0.27, 9: 218.7},
        21: {3: "TCS-2", 5: 2, 6: 225.0, 7: 0.27, 9: 121.5},
        22: {8: "Total", 9: 1240.2, 10: "Cum"},
        23: {8: "Say", 9: 1240.2, 10: "Cum"},
    }


def test_measurement_sheet_parsed_into_items_blocks_and_inputs():
    items = parse_measurement("Mes-X", sheet())
    assert [i.s_no for i in items] == [1, 2]
    b = items[0].blocks[0]
    assert (b.label, b.length_note, [r.code for r in b.rows]) == ("Reconstruction of MCW", "Total Length", ["TCS-1", "TCS-2"])
    assert b.length_sum.coord == "F12" and b.rows[0].cells["length"].coord == "F10"
    assert items[0].cells["total"].value == 15000 and items[0].cells["say"].value == 1.5   # first Total, then Say
    assert items[1].blocks[0].label == "Earthen Drain"
    assert items[1].inputs[0].cells["depth"].value == 2000.0       # a total brought in from elsewhere


def test_abstract_sheet_parsed():
    rows = {5: {1: "Sr. No.", 2: "Quantity", 3: "Unit.", 4: "Reference", 5: "Description of Items", 6: "Rate",
                7: "Unit.", 8: "Amount"},
            6: {1: 1, 2: 1.5, 3: "Hectare", 4: "2.3 (ii) A", 5: "Clearing", 6: 41599, 7: "Hectare", 8: 62398.5},
            8: {2: "Total Rs.", 7: 62398.5}}
    [a] = parse_abstract("Abs-X", rows)
    assert a.sr == 1 and a.cells["reference"].value == "2.3 (ii) A" and a.cells["rate"].coord == "F6"


def test_repeated_header_keeps_both_columns():
    rows = {2: {1: "ITEM NO", 2: "ITEM", 3: "RATE", 4: "UNIT", 8: "RATE"},
            4: {1: 3.16, 2: "EMBANKMENT_BORROW", 3: 148.77, 4: "Cum", 8: 148.70}}
    [t] = detect_tables("RA", rows)
    assert t.headers[3] == "RATE" and t.headers[8] == "RATE [col H]"
    cells = t.records[0].cells
    assert cells["RATE"].value == 148.77 and cells["RATE [col H]"].value == 148.70


def _row(code, length, nos=2, width=5.0, depth=None, row_no=1):
    attrs = {"length_m": {"value_norm": str(length)}, "nos": {"value_norm": str(nos)},
             "width_m": {"value_norm": str(width)}, "quantity": {"value_norm": "0", "unit": "Sqm"}}
    if depth is not None:
        attrs["depth_m"] = {"value_norm": str(depth)}
    return MRow(row_no, code, attrs)


def test_blocks_compared_directly_or_as_a_share_of_the_length_table():
    sched = Schedule("issued", "d", {"TCS-1": 1000.0, "TCS-2": 500.0}, {"TCS-1": 3, "TCS-2": 1}, {})
    net = Block(1, 1, "Reconstruction of MCW", "Net Length", [_row("TCS-1", 900.0), _row("TCS-2", 500.0)])
    drain = Block(2, 1, "Earthen Drain", None, [_row("TCS-1", 405.0, width=0.27), _row("TCS-2", 225.0, width=0.27)])
    odd = Block(3, 1, "Other", None, [_row("TCS-1", 10.0), _row("TCS-2", 77.0)])
    cmps = compare_blocks([Item(1, "a", {}, [net]), Item(2, "b", {}, [drain]), Item(3, "c", {}, [odd])], sched)
    by = {c.block.item: c for c in cmps}
    assert by[1].kind == "direct" and [c.code for c in by[1].differing] == ["TCS-1"] and by[1].covers_schedule
    assert by[2].kind == "share" and by[2].share == 0.45
    assert by[2].codes[0].issued == 450.0 and by[2].codes[0].diff == -45.0
    assert by[3].kind == "not_compared" and "constant share" in by[3].reason


def test_quantity_at_issued_length_holds_nos_width_depth():
    r = _row("TCS-1", 900.0, nos=1, width=21.5, depth=0.2)
    assert abs(r.recomputed() - 3870.0) < 1e-9
    assert abs(r.recomputed(1000.0) - 4300.0) < 1e-9
    assert CodeCmp("TCS-1", 900.0, 1000.0, r).diff == -100.0


def test_units_and_rupees():
    assert X.factor("Sqm", "Hectare") == 1e-4 and X.factor("Sqmt", "Sqm") == 1.0 and X.factor("Cum", "Sqm") is None
    assert X.indian(1252034.5) == "12,52,034.50" and X.indian(961840.6) == "9,61,840.60"
    assert X.crore(62_327_673) == "Rs 6.23 Cr" and X.rupees(123_865) == "Rs 1.24 lakh"


def test_item_ranges():
    assert _items([6, 7, 8, 15, 16, 17]) == "6–8, 15–17"
    assert _items([1, 6, 7, 8, 9, 10, 12, 13, 14]) == "1, 6–10, 12–14"
    assert _items([9, 10]) == "9, 10"
