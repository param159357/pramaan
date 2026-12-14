"""I-family internal-consistency checks and TPL-03 — logic on synthetic data, no samples needed.

Each parser gets the text shape it was built on (copied from the sample documents) and the look-alike that
must not be read: a culvert dimension row, a deck width, a partial guard rail, '(Cum)' as a unit.
"""
from __future__ import annotations

import json

import pytest

from app import db
from app.observe.observation import FINDING, NOTE, PASS
from app.validate import internal as I
from app.validate import template

CASE = "C1"


@pytest.fixture
def con(tmp_path):
    p = db.init_db(tmp_path / "t.db")
    c = db.connect(p)
    c.execute("INSERT INTO cases(case_id, name, project) VALUES (?,?,?)", (CASE, "t", "NH753B"))
    db.seed_datum_map(c, CASE)
    return c


def add_doc(con, doc_id: str, role: str, pages: dict[int, str], kind: str = "pdf", label: str | None = None):
    con.execute("INSERT INTO documents(doc_id, case_id, filename, path, kind, role, role_label) VALUES (?,?,?,?,?,?,?)",
                (doc_id, CASE, f"{doc_id}.{kind}", f"/nowhere/{doc_id}.{kind}", kind, role, label or role.title()))
    for n, t in pages.items():
        con.execute("INSERT INTO pages(doc_id, page_no, kind, text) VALUES (?,?,?,?)", (doc_id, n, "digital", t))
    con.commit()


# ---- I-04 ------------------------------------------------------------------------------------------

def test_box_culvert_statement_shapes():
    kinds = lambda t: [(x["kind"], x["n"]) for x in I.box_culvert_statements(t)]   # noqa: E731
    assert kinds("14 Box Culverts 94 Nos.") == [("proposed", 94)]
    assert kinds("7 Box Culvert 01 - 57 Nos. 37 Nos. 95 Nos.") == [("proposed", 95)]
    assert I.box_culvert_statements("7 Box Culvert 01 - 57 Nos. 37 Nos. 95 Nos.")[0]["parts"] == [1, 57, 37]
    assert kinds("Box Culverts (Nos.) 21 92") == [("existing", 21), ("proposed", 92)]
    assert kinds("6. Box Culvert = 21 Nos.") == [("existing", 21)]
    assert kinds("7.2.4 Construction of Box Culverts:") == []


def test_i04_finding_names_each_table_and_pass(con):
    add_doc(con, "d", "DPR", {
        26: "Table 6-2 Key Features of the Proposed Alignment\n14 Box Culverts 94 Nos.",
        32: "Table 6-8 Proposed improvement to structures\n7 Box Culvert 01 - 57 Nos. 37 Nos. 95 Nos.",
        57: "Table 14-1 Salient features\nBox Culverts (Nos.) 21 92",
        7: "Table 6-2 Key Features ..................................... 26"}, label="DPR Main Report")
    o = I.i04(con, CASE)[0].finalize()
    assert o["status"] == FINDING and o["severity"] == "MAJOR"
    for s in ("94 (Table 6-2 p26)", "95 (Table 6-8 p32)", "92 (Table 14-1 p57)"):
        assert s in o["title"]
    assert "1 + 57 + 37 = 95" in o["summary"]
    con.execute("UPDATE pages SET text='Table 6-8\n7 Box Culvert 01 - 54 Nos. 37 Nos. 92 Nos.' WHERE page_no=32")
    con.execute("UPDATE pages SET text='Table 6-2\n14 Box Culverts 92 Nos.' WHERE page_no=26")
    assert I.i04(con, CASE)[0].status == PASS


# ---- I-05 ------------------------------------------------------------------------------------------

def test_i05_land_two_ways_with_derivation(con):
    add_doc(con, "d", "DPR", {
        26: "Table 6-2 Key Features of the Proposed Alignment",
        27: "Additional Land to be acquired 163.4213 Ha\n17\n(Ha.) (Approx.) (68.222 Ha Pvt Land)",
        40: "It is identified that approximately 45.2631 Ha of reserved forest land needs to be diverted",
        43: "It is identified that approx. 35.3848 Ha of protected forest land needs to be diverted",
        46: "8.2. Land Acquisition Requirements\nOut of 259.9149 Ha land required for the project, 122.6518 Ha land is "
            "already available as\nEROW. Therefore, additional ROW required for the project is 137.2631 Ha (out of "
            "which\n70.0778 Ha is private land)."}, label="DPR Main Report")
    o = I.i05(con, CASE)[0].finalize()
    assert o["status"] == FINDING
    assert "163.4213 Ha (p27) vs 137.2631 Ha (p46)" in o["title"] and "68.222 vs 70.0778" in o["title"]
    assert "reconciles exactly" in o["summary"] and "Table 6-2" in o["summary"] and "§8.2" in o["summary"]
    assert json.loads(o["detail"])["forest_diverted_sum"] == "80.6479"


# ---- I-06 ------------------------------------------------------------------------------------------

def test_i06_resolves_junctions_against_structure_tables(con):
    add_doc(con, "d", "DPR", {
        33: "Table 6-9 Proposed Flyover\n1 121+325 9x30 11.0 -\nTable 6-10 Proposed VUP Locations\n"
            "1. 130+250 1 x 20 - 4-Lane + PS New Construction\nTable 6-11 Proposed LVUP Locations\n"
            "1. 124+400 1 x 12 - 4-Lane + PS New Construction\n2. 126+080 1 x 12 - 4-Lane + PS New Construction\n",
        34: "Table 6-12 Proposed PUP Locations\n1. 121+080 1 x 7 - New Construction",
        37: "Table 6-16 Location of Junctions with Grade Separated Structures\n1 121+350 Ukai - SH - 10 - 150\n"
            "2 124+440 Kodba - VR - 7 - 150\n3 126+080 - Devmogra - VR - 5\n",
        38: "5 130+250 - VR - 7 - 150\n7. Environmental Impact Assessment\n1 999+999 must not be read"},
            label="DPR Main Report")
    o = I.i06(con, CASE)[0].finalize()
    assert o["status"] == FINDING and o["datum"] == "DESIGN"
    assert "2 of 4 junctions" in o["title"]
    assert "121+350 vs Flyover 121+325" in o["title"] and "124+440 vs LVUP 124+400" in o["title"]
    assert "121+080" not in o["title"]                      # a PUP is not a junction structure


# ---- I-07 ------------------------------------------------------------------------------------------

def test_label_role_reads_cum_as_unit_or_running_total():
    assert I.label_role("Cum. Cut Vol. (Cu.m.)") == "cumulative"
    assert I.label_role("Fill Volume (Cu.m.)") == "volume"
    assert I.label_role("Filter Media (Cum) LHS") == "volume"           # unit, not cumulative
    assert I.label_role("Fill Area (Sq.m.)") == "area"


def test_column_roles_find_shifted_labels():
    # columns: 0 chainage, 1 cut area, 2 cut vol, 3 fill area, 4 fill vol, 5 cum cut
    rows, cum = [], 0.0
    areas = [(0.4, 10.0), (0.0, 11.0), (0.2, 15.0), (0.0, 16.0), (0.0, 17.0)] * 5
    for i, (ca, fa) in enumerate(areas):
        cv = 0 if i == 0 else (areas[i - 1][0] + ca) / 2 * 10
        fv = 0 if i == 0 else (areas[i - 1][1] + fa) / 2 * 10
        cum += cv
        rows.append([1000 + 10 * i, ca, cv, fa, fv, cum])
    roles = I.column_roles(rows, 0, [1, 2, 3, 4, 5])
    assert roles[2] == ("volume", 1) and roles[4] == ("volume", 3) and roles[5] == ("cumulative", 2)
    assert roles[1][0] == "area" and roles[3][0] == "area"


def test_column_roles_leave_underivable_columns_unknown():
    rows = [[1000 + 10 * i, 5.0 + i % 3, 40.0 * (i % 2)] for i in range(25)]
    roles = I.column_roles(rows, 0, [1, 2])
    assert roles[1][0] == "unknown" and roles[2][0] == "unknown"       # never reported as mislabelled


# ---- I-09 ------------------------------------------------------------------------------------------

def test_row_issues_cases():
    assert I.row_issues(144_700, 145_100, None, 400, "10.00", 450) == ["Total 450 m ≠ LHS + RHS = 400 m"]
    assert "longer than its From–To span" in I.row_issues(134_570, 134_800, None, 380, "5.50", 380)[0]
    assert "no side runs the From–To span" in I.row_issues(148_250, 149_560, None, 1060, "7.50", 1060)[0]
    assert I.row_issues(148_290, 149_560, 1270, 90, None, 1360) == []      # a partial guard rail on one side
    assert I.row_issues(161_145, 161_430, None, 285, "285", 285) == ["width column reads 285 m"]


def test_i09_reads_one_line_rows_only(con):
    add_doc(con, "b", "SCHEDULE_B", {
        8: "2.8.4 (a) Slip Road:\nFrom To LHS RHS\n"
           "9 146+660 147+740 1080 1080 7.50 2160 TCS-8A\n10 148+250 149+560 - 1060 7.50 1060 TCS-13\n"
           "20 144+700 145+100 - 400 10.00 450\n",
        27: "From To LHS RHS\n1 119+200 119+570 370 370 1.50 TCS-7A\n"}, label="Schedule B")
    o = I.i09(con, CASE)[0].finalize()
    assert o["status"] == FINDING and "2 length rows" in o["title"]
    assert "1,310 m from the chainages, 1,060 m printed" in o["summary"]
    assert "Total 450 m ≠ LHS + RHS = 400 m" in o["summary"]
    assert "119+200" not in o["title"]                     # no total column: the 1.50 width is not a total


# ---- I-10 (FN-3: span and total on one line) -----------------------------------------------------------

P41 = ("A. Major Bridges (Main Carriageway)\nTotal Proposed\nProposed Span Total\n"
       "(Nos. x Span (m)) Length (m) MCW SR\n1 133+100 3 x 30.00 90.00 Viaduct 2 x 12.775 - -\n"
       "4 147+970 3 x 35.35 106.06 Stream 2 x 12.775 - 45°\n")


def test_span_rows_read_on_one_line_and_exact():
    ms = I.span_tables(P41)
    assert [m.group(6) for m in ms] == ["90.00", "106.06"]
    # 106.06 is 3 × 25/cos45° = 106.066 cut to 2 dp, and 35.35 is 35.355 cut to 2 dp: within the rounding of both
    assert I.span_ok(3, "35.35", "106.06") == (True, I.Decimal("106.05"))
    assert I.span_ok(3, "30.00", "90.00")[0]
    assert not I.span_ok(3, "35.35", "106.08")[0]            # 3 cm: more than 3 × 0.005 + 0.005 can explain
    assert not I.span_ok(3, "30.00", "91.00")[0]


def test_span_tables_skip_widths_and_clearances():
    deck = "Span Arrangement\nSr. No. Chainage Deck Width (m)\n1 119+650 4 x 7.15 14.00\n"
    culv = "Design Span Vertical Clearance Total\n1 117+960 1 x 3.0 3.0 Balancing\n"
    assert I.span_tables(deck) == [] and I.span_tables(culv) == []


def test_i10_rounded_span_passes(con):
    add_doc(con, "b", "SCHEDULE_B", {41: P41}, label="Schedule B")
    o = I.i10(con, CASE)[0].finalize()
    assert o["status"] == PASS and "all 2 rows" in o["title"]


def test_i10_finding(con):
    add_doc(con, "b", "SCHEDULE_B", {41: P41.replace("106.06", "108.06")}, label="Schedule B")
    o = I.i10(con, CASE)[0].finalize()
    assert o["status"] == FINDING and "3 × 35.35 = 106.05, printed 108.06" in o["title"]


# ---- I-12 ------------------------------------------------------------------------------------------

def test_i12_formula_vs_value(con):
    add_doc(con, "pv", "PAVEMENT", {
        42: "Design axle repetitions for BUC analysis (for 6 hour day-time traffic), H =\n6255569\nC*D*E*F\n"
            "Proportion of tandem Axles, K3 0.170\nProportion of Tridem Axles, K4 = (1-K1-K2-K3) 0.040\n"
            "J =\n4378898\nC*D*E*G*I",
        43: "Tandem Axles = H * K3 * 2 1063447\nTridem Axles = H * K4 * 2 250223\nTandem Axles = J * K3 744413\n",
        49: "Fat Dam from Sing. Axles = 0.000 Fat Dam from Tand Axles = 0.000\nTotal Bottom-up Fatigue Damage due to "
            "single and tandem\n0.000 + 0.000 = 0.000"}, label="Pavement Design Report")
    o = I.i12(con, CASE)[0].finalize()
    assert o["status"] == FINDING and "2 of 3" in o["summary"]
    assert "H * K3 * 2" in o["title"] and "2,126,893" in o["summary"] and "1,063,447" in o["summary"]
    assert "design outcome does not change" in o["summary"]


# ---- I-18 ------------------------------------------------------------------------------------------

def test_vdf_tables_both_shapes():
    t = I.vdf_tables("Table 7-1 Calculated Vehicle Damage Factor\nLocation LCV Bus 2-Axle 3-Axle Multi Axle\n"
                     "Near Netrang 6.528 0.017 2.009 2.997 7.294\n")
    assert t[0]["vdf"]["LCV"] == I.Decimal("6.528") and t[0]["vdf"]["Multi"] == I.Decimal("7.294")
    t = I.vdf_tables("Multi\nLocation Direction LCV Bus 2-Axle 3-Axle\nAxle\nNear Netrang Both 0.017 6.528 2.009 2.997 7.294")
    assert t[0]["vdf"]["Bus"] == I.Decimal("6.528") and t[0]["vdf"]["Multi"] == I.Decimal("7.294")
    t = I.vdf_tables("1 Bus 6.528\n2 LCV 0.017\nNetrang - Dediapada -\n3 Near Netrang Both 2-Axle Truck 2.009")
    assert t[0]["kind"] == "annexure" and t[0]["vdf"] == {"Bus": I.Decimal("6.528"), "LCV": I.Decimal("0.017")}


def test_i18_swapped_table(con):
    add_doc(con, "pv", "PAVEMENT", {
        15: "Table 3-1 Summary of Vehicle Damage Factors\nMulti\nLocation Direction LCV Bus 2-Axle 3-Axle\nAxle\n"
            "Near Netrang Both 0.017 6.528 2.009 2.997 7.294",
        99: "Vehicle Type : LCV Chainage : Both", 100: "Actual VDF = 0.017",
        103: "Vehicle Type : Bus Chainage : Both", 104: "Actual VDF = 6.53"}, label="Pavement Design Report")
    add_doc(con, "tr", "TRAFFIC", {
        134: "Table 7-1 Calculated Vehicle Damage Factor\nLocation LCV Bus 2-Axle 3-Axle Multi Axle\n"
             "Near Netrang 6.528 0.017 2.009 2.997 7.294",
        137: "1 Bus 6.528\n2 LCV 0.017\n"}, label="Traffic Survey Report")
    obs = [o.finalize() for o in I.i18(con, CASE)]
    assert len(obs) == 1 and obs[0]["status"] == FINDING and obs[0]["severity"] == "MINOR"
    assert "the pavement design itself uses the correct VDF order" in obs[0]["summary"]
    assert "Table 7-1 p134" in obs[0]["title"] and "LCV 6.528, Bus 0.017" in obs[0]["title"]
    assert "swapped" in obs[0]["summary"] and "its own annexure" in obs[0]["summary"]
    assert "the field sheets" in obs[0]["title"]


# ---- I-19 ------------------------------------------------------------------------------------------

def test_i19_two_dates(con):
    add_doc(con, "pv", "PAVEMENT", {12: "The axle load survey for the present project was conducted near Netrang. "
                                        "The survey was carried out over a 24-hour period on 22nd April 2026.",
                                    96: "AXLE LOAD SURVEY\nDate : 22-04-2026 & 23-04-2026 Road Classification"},
            label="Pavement Design Report")
    add_doc(con, "tr", "TRAFFIC", {131: "The axle load survey ... carried out over a 24-hour period on 23rd April "
                                        "2026."}, label="Traffic Survey Report")
    o = I.i19(con, CASE)[0].finalize()
    # the field sheets name both days of one 24-hour survey: the record explains itself, a note, not a finding
    assert o["status"] == NOTE
    assert "22 April 2026" in o["title"] and "23 April 2026" in o["title"] and "22 & 23 April" in o["title"]
    assert "24-hour survey; every field sheet is headed 22 & 23 April" in o["summary"]


def test_i19_date_outside_the_sheets_is_a_finding(con):
    add_doc(con, "pv", "PAVEMENT", {12: "The axle load survey for the present project was conducted near Netrang. "
                                        "The survey was carried out over a 24-hour period on 25th April 2026.",
                                    96: "AXLE LOAD SURVEY\nDate : 22-04-2026 & 23-04-2026 Road Classification"},
            label="Pavement Design Report")
    add_doc(con, "tr", "TRAFFIC", {131: "The axle load survey ... carried out over a 24-hour period on 23rd April "
                                        "2026."}, label="Traffic Survey Report")
    o = I.i19(con, CASE)[0].finalize()
    assert o["status"] == FINDING and o["severity"] == "ADVISORY"
    assert "25 April 2026" in o["title"] and "23 April 2026" in o["title"]


def test_sheet_days_cover_only_when_the_texts_name_sheet_days():
    hdr = {"22-04-2026 & 23-04-2026": []}
    assert I.sheet_days_cover(hdr, ["22 April 2026", "23 April 2026"]) == "22 & 23 April"
    assert I.sheet_days_cover(hdr, ["22 April 2026", "25 April 2026"]) is None      # a date outside the sheets
    assert I.sheet_days_cover({"22-04-2026": [], "23-04-2026": []}, ["22 April 2026"]) is None


# ---- TPL-03 ----------------------------------------------------------------------------------------

def test_follow_stops_at_an_error():
    vals = {"E11": 5, "I11": 5, "I15": "#REF!"}
    forms = {"I11": "=PRODUCT(D11:H11)", "I15": "=SUM(I8:I14)", "I16": "=ROUNDUP(I15,0)"}
    assert template.follow(vals, forms, "E11") == [("I11", 5), ("I15", "#REF!")]


def test_reads_ignores_other_sheets():
    assert template._reads("=SUM(I8:I14)", "I11")
    assert not template._reads("='Other'!I11+1", "I11")
