"""Checks on synthetic tables, and the PDF reader's pure helpers."""
import pytest

from app.ingest.pdf import _GCell, _header_paths, _in_order, _logical_columns, _text_fallback, PageInfo, to_number
from app.ingest.classify import classify_document
from app.validate import arithmetic, formula, template
from app.validate.data import Row, TableData
from app.validate.intervals import Seg, Source, compare


def row(i, kind="row", etype="COST_LINE", **vals):
    r = Row(f"t:r{i}", i, kind, etype, None)
    for k, v in vals.items():
        r.attrs[k] = dict(value_norm=None if v is None else str(v), value_raw=None if v is None else str(v),
                          attribute=k, doc_id="d", sheet="S", cell=f"A{i}", page_no=None, bbox=None, confidence=1.0)
    return r


def table(rows, where="RECAP (HAM)"):
    return TableData("d:t", "d", "Cost Estimate", where, {}, rows)


# ---- formula.py -----------------------------------------------------------------

RECAP = [  # the shape of RECAP (HAM), amounts in Rs Cr
    row(1, sr_no="1", description="Road Work", amount_cr=700.0),
    row(2, sr_no="2", description="Bridges", amount_cr=90.08),
    row(3, kind="total", sr_no=None, description="Total Civil Cost:", amount_cr=790.08),
    row(4, sr_no="(A)", description="Total Civil Cost incl. labour cess & utility", amount_cr=840.35),
    row(5, sr_no="i", description="GST @ 18% on Civil Cost", amount_cr=151.26),
    row(6, sr_no="(B)", description="Total Estimated Civil Construction Cost with GST (A+i):", amount_cr=991.61),
    row(7, sr_no="ii", description="IC", amount_cr=8.40),
    row(8, sr_no="(C)", description="Total Estimated Project Cost (B+ii):", amount_cr=1000.01),
    row(9, sr_no="(D)", description="Centages", amount_cr=83.62),
    row(10, sr_no="(E)", description="Pre-construction", amount_cr=104.63),
    row(11, sr_no=None, description="Total Project Cost (B+C+D+E):", amount_cr=1188.26),
]


def test_formula_label_mismatch_is_found_and_explained():
    obs = formula.check_table(table(RECAP))
    bad = [o for o in obs if o.check_id == "I-02" and o.status == "finding"]
    assert len(bad) == 1
    o = bad[0]
    assert o.detail["label"] == "(B+C+D+E)"
    assert "2,179.87" in o.title and "1,188.26" in o.title
    assert o.detail["reproduced_by"].startswith("C at row 8")
    assert "(omitting B)" in o.detail["reproduced_by"]


def test_formula_passes_and_unlabelled_total():
    obs = formula.check_table(table(RECAP))
    p = next(o for o in obs if o.status == "pass")
    labels = [x["label"] for x in p.detail["passes"]]
    assert "Total Civil Cost:" in labels                      # Σ of the two numbered items
    assert any("(A+i)" in x for x in labels) and any("(B+ii)" in x for x in labels)


def test_undefined_identifier_is_a_finding():
    rows = [row(1, sr_no="(A)", description="a", amount_cr=1.0),
            row(2, sr_no="(B)", description="b", amount_cr=2.0),
            row(3, sr_no=None, description="Total (A+B+E):", amount_cr=3.0)]
    o = next(o for o in formula.check_table(table(rows)) if o.status == "finding")
    assert o.detail["missing"] == ["E"] and "does not exist" in o.title


def test_identifier_defined_only_below_is_unevaluable_not_guessed():
    rows = [row(1, sr_no="(A)", description="a", amount_cr=1.0),
            row(2, sr_no=None, description="Total (A+B):", amount_cr=3.0),
            row(3, sr_no="(B)", description="b", amount_cr=2.0)]
    obs = formula.check_table(table(rows))
    assert not [o for o in obs if o.status == "finding"]
    assert obs[0].status == "unevaluable" and obs[0].detail["unevaluable"]


def test_duplicate_identifiers():
    rows = [row(1, sr_no="(B)", description="x", amount_cr=0.0), row(2, sr_no="(B)", description="y", amount_cr=5.0),
            row(3, sr_no="i", description="p", amount_cr=1.0), row(4, sr_no="i", description="q", amount_cr=1.0)]
    o = next(o for o in formula.check_table(table(rows)) if o.check_id == "I-11")
    assert set(o.detail["duplicates"]) == {"B", "i"}


# ---- intervals.py ---------------------------------------------------------------

def src(name, segs):
    return Source(TableData(name, name, name, "T1", {}, []), [Seg(f, t, c, t - f, i) for i, (f, t, c) in enumerate(segs)])


def test_interval_compare():
    a = src("A", [(0, 100, "TCS-1"), (100, 250, "TCS-2"), (250, 400, "TCS-1")])
    b = src("B", [(0, 100, "TCS-1"), (100, 250, "TCS-2"), (250, 400, "TCS-1")])
    c = src("C", [(50, 120, "TCS-1"), (120, 300, "TCS-3")])
    ab, ac = compare(a, b), compare(a, c)
    assert ab.agrees and ab.shared == 4 and ab.identical == 3
    assert not ac.agrees and ac.shared == 0 and ac.identical == 0
    assert 0 < ac.sample_agree < ac.sample_n


# ---- arithmetic.py --------------------------------------------------------------

def gen(i, kind="row", **v):
    return row(i, kind=kind, etype="TABLE_ROW", **v)


def test_column_total_found_and_passed():
    rows = [gen(i, sr_no=str(i), length_m=l) for i, l in enumerate([4150, 2420, 280], 1)]
    good = rows + [gen(4, kind="total", length_m=6850)]
    bad = rows + [gen(4, kind="total", length_m=6854)]
    assert arithmetic.column_totals([table(good, "D")])[0].status == "pass"
    o = arithmetic.column_totals([table(bad, "D")])[0]
    assert o.status == "finding" and o.detail["computed"] == 6850 and o.detail["stated"] == 6854


def test_implicit_subtotal_and_sheet_chain():
    t1 = table([gen(1, sr_no="1", slab_area=100.0), gen(2, sr_no="2", slab_area=50.0)], "Bridge")
    t2 = table([gen(3, sr_no="1", slab_area=10.0), gen(4, sr_no="2", slab_area=20.0),
                gen(5, slab_area=30.0),                        # unlabelled sub-total of rows 3–4
                gen(6, kind="total", slab_area=180.0)], "Bridge")
    t2.table_id = "d:t2"
    for r in t2.rows:
        r.record_id = "t2:" + r.record_id
    chain = arithmetic.chains([t1, t2])
    assert len(chain) == 1 and len(chain[0]) == 2
    assert arithmetic.column_totals(chain[0])[0].status == "pass"


def test_mixed_units_are_not_summed():
    rows = [gen(1, sr_no="1", qty=10, unit="Sqm"), gen(2, sr_no="2", qty=5, unit="Cum"), gen(3, kind="total", qty=99)]
    assert arithmetic.column_totals([table(rows, "s29")])[0].status == "unevaluable"


# ---- template.py ----------------------------------------------------------------

def test_template_signals():
    hits = template.scan("corrected as per the prescribed standards for [plain/rolling] terrain")
    assert hits[0][0] == "unfilled placeholder" and hits[0][1] == "[plain/rolling]"
    hits = template.scan("4-L+PS of Bijni to Mandi section from existing Km 202.815 to Km 208.000 of NH-20")
    assert hits and hits[0][0] == "chainage range outside the project"
    assert template.scan("measured along the project stretch from Ch. 180+000 to Ch. 265+500")
    # a growth-rate derivation naming another state is T-10 (validate/traffic.py), not template residue
    assert not template.scan("regression of vehicles of Assam with respect to NSDP")
    assert template.scan("as adopted on the Assam section of the corridor")[0][0].startswith("another state")
    # this project's own ranges, in either datum, are not residual text
    assert not template.scan("Design Ch. 116+670 to Design Ch. 172+900; existing km 118+745 to km 175+100")
    assert not template.scan("Gujarat and Maharashtra border")


# ---- PDF helpers ---------------------------------------------------------------

def test_logical_columns_and_header_attachment():
    # Schedule B shape: header 'Chainage (km)' spans From and To; 'Sr.'/'No.' split over two rows
    header = [[_GCell("Sr.", (10, 0, 30, 10)), _GCell("Chainage (km)", (40, 0, 120, 10)),
               _GCell("Length", (125, 0, 160, 10))],
              [_GCell("No.", (10, 10, 30, 20)), _GCell("From", (42, 10, 78, 20)), _GCell("To", (82, 10, 118, 20)),
               _GCell("(m)", (125, 10, 160, 20))]]
    data = [[_GCell("1", (8, 20, 28, 30)), _GCell("116+670", (45, 20, 75, 30)), _GCell("117+240", (85, 20, 115, 30)),
             _GCell("570", (130, 20, 155, 30))]]
    cols = _logical_columns(data)
    assert len(cols) == 4
    assert list(_header_paths(header, cols).values()) == ["Sr. No.", "Chainage (km) / From", "Chainage (km) / To",
                                                           "Length (m)"]


def test_text_fallback_and_cross_check():
    text = "TCS Schedule\n1 116+670 117+240 570 TCS-1 Widening\n2 117+240 118+850 1610 TCS-12 Depressed\n" \
           "3 118+850 119+200 350 TCS-1 Widening\nnot a row"
    t = _text_fallback("d", PageInfo(1, "digital", len(text), 0, 0, text), 1)
    assert len(t.records) == 3 and t.records[1].cells["Chainage / From"].value == "117+240"
    assert _in_order(["116+670", "117+240", "570"], "1 116+670 117+240 570 TCS-1")
    assert not _in_order(["117+240", "116+670"], "1 116+670 117+240 570 TCS-1")
    assert to_number("24,760") == 24760 and to_number("TCS-1") is None


@pytest.mark.parametrize("name,role", [
    ("TCS Schedule NH-753B (02-09-2026).pdf", "TCS_SCHEDULE"), ("Schedule B (NH-753B).pdf", "SCHEDULE_B"),
    ("PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx", "PATSC"),
    ("Cost Estimate - Road works (R4) (15.09.2026).xlsx", "COST_ESTIMATE"),
    ("NH 753B TCS -02-09-2026.pdf", "TCS_DRAWINGS"), ("NH 753B Draft DPR (Main Report)-R1.pdf", "DPR"),
])
def test_document_roles(name, role):
    assert classify_document(name)[0] == role
