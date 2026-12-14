"""R-family schedule-validation checks and TPL-02 — logic on synthetic data, no samples needed.

Each parser gets the text shape it was built on (copied from the sample documents) and the look-alike that
must not be read: a table-of-contents line, a list of codes, a side table, an item description.
"""
from __future__ import annotations

import json

import pytest

from app import db
from app.observe.observation import FINDING, PASS
from app.validate import consistency as C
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


# ---- R-05 -------------------------------------------------------------------------------------

def test_extent_reads_title_block_with_page_number_between():
    t = "Dediapada-Netrang Section (Design Ch. 116+670 1 to Design Ch. 172+900) of NH-753B"
    assert [e for e, _, _ in C.extent_statements(t, 116_670)] == [172_900]
    assert [e for e, _, _ in C.extent_statements("1 116+670 172+898 Flexible", 116_670)] == [172_898]


def test_extent_ignores_local_ranges_and_ranges_with_a_chainage_between():
    assert C.extent_statements("116+670 117+250 580", 116_670) == []            # a 580 m row, not the project
    assert C.extent_statements("116+670 120+620 3950 TCS 172+900", 116_670) == []


def test_r05_finding_and_pass(con):
    add_doc(con, "b", "SCHEDULE_B", {1: "Section (Design Ch. 116+670 to Design Ch. 172+900)",
                                     2: "Section (Design Ch. 116+670 to Design Ch. 172+900)"})
    add_doc(con, "d", "DPR", {26: "No. From To 116+670 172+898 Flexible 56.228"}, label="DPR Main Report")
    o = C.r05(con, CASE)[0].finalize()
    assert o["status"] == FINDING and "172+900" in o["title"] and "172+898" in o["title"]
    assert "56.230 km vs 56.228 km" in o["summary"]
    con.execute("DELETE FROM pages WHERE doc_id='d'")
    assert C.r05(con, CASE)[0].status == PASS


# ---- R-08 -------------------------------------------------------------------------------------

def test_axle_statements_text_and_vdf_table():
    dpr = "4.2. Axle Load Survey Axle load surveys were conducted Ch. 121+150 near Sagbara town to understand"
    pav = "The axle load survey for the present project was conducted near Netrang. The survey was carried out"
    tbl = "Table 3-1 Summary of Vehicle Damage Factors Multi Location Direction LCV Bus 2-Axle 3-Axle Axle Near Netrang Both"
    assert [(p, c) for p, c, *_ in C.axle_statements(dpr)] == [("Sagbara", 121_150)]
    assert [(p, c) for p, c, *_ in C.axle_statements(pav)] == [("Netrang", None)]
    assert [p for p, *_ in C.axle_statements(tbl)] == ["Netrang"]
    assert C.axle_statements("An Axle Load Survey is conducted to determine the magnitude") == []


def test_r08_reports_the_odd_location(con):
    add_doc(con, "d", "DPR", {17: "Axle load surveys were conducted Ch. 121+150 near Sagbara town to understand"},
            label="DPR Main Report")
    add_doc(con, "p", "PAVEMENT", {12: "The axle load survey for the present project was conducted near Netrang. "
                                       "The survey was carried out on 22nd April 2026"})
    add_doc(con, "t", "TRAFFIC", {16: "4.3 TRAFFIC SURVEY LOCATION 1 – Near Netrang Chokdi (CH. 172+300) Table 4-2",
                                  131: "The axle load survey for the present project was conducted near Netrang."})
    o = C.r08(con, CASE)[0].finalize()
    assert o["status"] == FINDING and o["severity"] == "MAJOR"
    assert "121+150 near Sagbara" in o["title"] and "51.1 km" in o["title"]


# ---- R-02 -------------------------------------------------------------------------------------

def test_terrain_statements_skip_placeholder():
    assert [l for l, *_ in C.terrain_statements("Terrain Plain and Rolling 1.Major Bridges")] == ["Plain and Rolling"]
    assert [l for l, *_ in C.terrain_statements("passes through rolling terrain in tribal")] == ["Rolling"]
    assert C.terrain_statements("as per the prescribed standards for [plain/rolling] terrain") == []


def test_workbook_terrain_blocks():
    rows = [(4, ["Sr. No.", "Chainage (km)", None, "Length (m)", "TCS No.", "Lane", "Terrain Classification"]),
            (5, [None, "From", "To", None, None, None, None]),
            (7, [1, 136100, 138100, 2000, "TCS-1", "x", "Plain"]),
            (8, [2, 138100, 140430, 2330, "Retained", "x", "Plain"]),
            (9, [None, None, "Total:", 4330, None, None, None]),
            (12, ["Sr. No.", "TCS  No.", "Length (Km)", None, None, None, "Terrain"]),
            (13, [1, "TCS-1", 16.79, None, None, None, "Plain & Rolling"])]
    b = C.workbook_terrain(rows)
    assert [dict(x["values"]) for x in b] == [{"Plain": 2}, {"Plain & Rolling": 1}]
    assert b[0]["chainage"] == (136100, 140430) and b[0]["rows"] == (7, 8)


# ---- R-03 -------------------------------------------------------------------------------------

def test_minor_bridge_counts_patterns_and_no_double_read():
    t = ("Sr. Structure Retain Widening Reconstruction New Construction Total 3 Minor Bridge 04 - 19 Nos. 07 Nos. 30 Nos. "
         "Minor Bridges (Nos.) 21 26 ROBs "
         "Minor Bridges | Total = 26 Nos. | Reconstruction = 19 Nos. New Construction = 07 Nos. "
         "2 Major Bridge 05 - 3 Minor Bridge 26 - 4 Canal Syphon 02 "
         "2. Minor Bridge = 21 Nos. 3. Flyovers (d) No. of Minor Bridges 20 (e)")
    counts = C.minor_bridge_counts(t)
    got = [(d["state"], d["count"]) for d in counts]
    # Table 6-8: Retain 04 | Widening - | Reconstruction 19 | New 07 | Total 30 — 26 proposed, 30 with the 4 retained
    assert got == [("proposed", 26), ("proposed", 26), ("proposed", 26), ("proposed", 26),
                   ("existing", 21), ("existing", 20)]
    assert counts[0]["total_incl_retained"] == 30 and counts[0]["parts"]["retain"] == "04"
    assert ("proposed", 4) not in got           # 'Minor Bridge 04 -' inside the Table 6-8 row is not a count


def test_workbook_minor_bridges_reads_structure_sheets_only():
    wb = {"Bridge": [(4, [1, 117585, "Minor Bridge"]), (5, [2, 119192, "Minor Bridge"])],
          "SR VOL": [(4, [2, 116690, 0, "Cum", 117585, "Minor Bridge", 4])],
          "Minor Bridge": [(5, [1, 24580, 65420, "Minor Bridge"])]}
    got = {w["sheet"]: (w["n"], w["chainage"]) for w in C.workbook_minor_bridges(wb)}
    assert got == {"Bridge": (2, (117585, 119192)), "Minor Bridge": (1, (24580, 24580))}


# ---- R-04 -------------------------------------------------------------------------------------

def test_schedule_a_tables():
    t = ("8. Minor Bridges\nThe Site includes the following Minor Bridges:\n1 119+650 4 x 7.15 14.00\n"
         "2 121+260 2 x 6.40 14.26\nBox Type\n3 123+650 2 x 8.60 15.50\n9. Culverts\n"
         "1 118+990 Pipe Culvert 1 0.9\n2 120+450 Box Culvert 1 5\n3 121+660 Pipe Culvert 1 0.9 Canal Syphon\n"
         "10. Total number of structures")
    assert C.schedule_a_tables(t) == dict(minor_bridges=3, box_culverts=1, pipe_culverts=1, canal_syphons=1)


def test_r04_blames_schedule_a_total_when_its_own_list_disagrees(con):
    add_doc(con, "a", "SCHEDULE_A", {7: "8. Minor Bridges\n1 119+650 4 x 7.15 14.00\n2 121+260 2 x 6.40 14.26\n"
                                        "9. Culverts\n1 120+450 Box Culvert 1 5\n10. Total number of structures\n"
                                        "(a) No. of Major Bridges 01 (d) No. of Minor Bridges 1 (f) No. of Box Culverts 1 "
                                        "(g) No. of Pipe Culverts 0 (i) No. of Canal Syphon 0"})
    add_doc(con, "d", "DPR", {11: "Structures along the Project 1.Major Bridges = 01 Nos. 2. Minor Bridge = 2 Nos. "
                                  "6. Box Culvert = 1 Nos. 7. Pipe Culvert = 0 Nos."}, label="DPR Main Report")
    o = C.r04(con, CASE)[0].finalize()
    assert o["status"] == FINDING
    assert "§10 total says 1" in o["title"] and "§8 list has 2" in o["title"] and "DPR Main Report says 2" in o["title"]


# ---- R-07 -------------------------------------------------------------------------------------

def test_survey_rows_both_tables():
    t = ("Table 4-1 Traffic Survey Schedule 6 TVC-2 21.628544 73.39128 164+000 07-03-2026 Road near Netrang "
         "7 OD 21.536478 73.810487 Near Sagbara 121+150 21-04-2026 "
         "Table 4-2 Schedule of Traffic Volume Count Survey using ATCC 2 172+270 21.628544 73.39128 HS-2")
    r = C.survey_rows(t)
    assert [(x["table"], x["name"], x["ch"]) for x in r] == [("4-1", "TVC-2", 164_000), ("4-1", "OD", 121_150),
                                                            ("4-2", "ATCC-2", 172_270)]


def test_project_onto_straight_line():
    # three markers 100 m apart due north; a point 20 m east of the middle one
    lat0, lon0 = 21.6, 73.4
    dlat = 100 / 110_574
    mk = [(1000, lon0, lat0), (1100, lon0, lat0 + dlat), (1200, lon0, lat0 + 2 * dlat)]
    import math
    dlon = 20 / (111_320 * math.cos(math.radians(lat0 + dlat)))
    c, d = C.project_onto(mk, lat0 + dlat, lon0 + dlon)
    assert abs(c - 1100) < 0.5 and abs(d - 20) < 0.5


# ---- R-09 / R-10 ------------------------------------------------------------------------------

def test_lvup_tables_and_toc_is_skipped():
    sb = ("2.9.3 Light Vehicle Underpasses (LVUP)\n1 124+400 22.50 Yes 1 x 12 4.0 -\n"
          "3 128+035 22.50 Yes 1 x 12 4.0 20o\n4 136+310 22.50 Yes 1 x 12 4.0 -\n2.9.4 Small Vehicle")
    dp = ("Table 6-11 Proposed LVUP Locations ......... 33\nTable 6-12 Proposed PUP ...\n"
          "Table 6-11 Proposed LVUP Locations\nSr. Design\n1. 124+400 1 x 12 - 4-Lane + PS New\n"
          "3. 128+035 1 x 12 - 4-Lane + PS New\n4. 136+305 1 x 12 - 4-Lane + PS New\nTable 6-12 Proposed PUP")
    assert [(x["ch"], x["skew"]) for x in C.schedule_b_lvups(sb)] == [(124_400, None), (128_035, "20"), (136_310, None)]
    assert [(x["ch"], x["skew"]) for x in C.dpr_lvups(dp)] == [(124_400, None), (128_035, None), (136_305, None)]


def test_major_bridge_mentions_both_tables():
    t = ("4 Major Bridge 147+960 45° 1.5 1.5 - Stream\n"
         "4 147+970 3 x 35.35 106.06 Stream 2 x 12.775 - 45°\n5 160+670 3 x 30.00 90.00 Stream 2 x 12.775 - -\n")
    assert [(c, s) for c, s, *_ in C.major_bridge_mentions(t)] == [(147_960, "45"), (147_970, "45"), (160_670, "")]


# ---- R-11 -------------------------------------------------------------------------------------

def test_classify_curves_agree_differ_partial_na():
    issued = [(0, 1000, "TCS-1"), (1000, 2000, "TCS-8A"), (2000, 3000, "TCS-2")]
    curves = [dict(sr=1, b=100, c=200, tcs="TCS-1"),          # agree
              dict(sr=2, b=1100, c=1200, tcs="TCS-8"),        # differ (suffix only)
              dict(sr=3, b=1900, c=2300, tcs="TCS-2"),        # partial, midpoint in TCS-2
              dict(sr=4, b=1700, c=2100, tcs="TCS-8A"),       # partial, midpoint in TCS-8A
              dict(sr=5, b=2500, c=2600, tcs="#N/A")]
    r = C.classify_curves(curves, issued)
    assert [c["sr"] for c in r["agree"]] == [1]
    assert [c["sr"] for c in r["differ"]] == [2]
    assert [c["sr"] for c in r["partial"]] == [3, 4]
    assert [c["sr"] for c in r["na"]] == [5]
    assert [c["sr"] for c in r["midpoint_differ"]] == [2]


# ---- R-14 -------------------------------------------------------------------------------------

def test_segment_starts_row_sentence_and_code_list():
    pages = [dict(page_no=8, text="2.8.4 (a) Slip Road: lengths\n10 148+250 149+560 - 1060 7.50 1060 TCS-13\n"
                                  "11 151+040 151+710 670 670 5.50 1340 TCS-8B"),
             dict(page_no=18, text="2.10 Typical Cross Section\n83 148+500 149+560 1060 TCS-13A on RHS"),
             dict(page_no=25, text="5.3.1 Main carriageway rules\nAdditionally (i) between design chainage km 148+250 "
                                   "to 149+560 (LHS) and (ii) km 120+620 to 121+800 (RHS) shall be rigid as per TCS-13 with"),
             dict(page_no=59, text="10.1 Traffic Management\n148+300 149+560 1260 Widening Yes roads TCS - 13,\n"
                                   "150+000 151+000 1000 Widening")]
    for p in pages:
        p.update(doc_id="b", doc="Schedule B")
    hits = C.segment_start_statements(C.sectioned_pages(pages), 148_500, 149_560, "TCS-13A")
    got = sorted((h["start"], h["section"], h["length"]) for h in hits)
    assert got == [(148_250, "2.8.4", 1060), (148_250, "5.3.1", None), (148_500, "2.10", 1060)]


def test_heading_ignores_table_numbers():
    sp = C.sectioned_pages([dict(page_no=1, text="2.8.4 (a) Slip Road:\n10.00 (LHS)/\n7.50 (RHS)\n10 148+250")])
    assert C.section_at(sp[0][1], 40) == "2.8.4"


# ---- TPL-02 -----------------------------------------------------------------------------------

def test_sheet_hits_foreign_title_but_not_item_descriptions():
    own = [("A1", "Name of Work: Consultancy Services for Preparation of DPR for Upgradation of Existing 2-Lane to "
                  "4-Lane of Netrang – Dediapada - Sagbara - GJ/MH Border Section of NH-753B in Gujarat"),
           ("E7", "Construction of embankment with approved material obtained from borrow pits with all lifts and leads")]
    assert template.sheet_hits(own) == []
    foreign = [("A1", "Name of Work: Preparation of DPR for Widening of Pipli – Bhavnagar-Section: From km. 136/025 "
                      "to 169/328 Near Adhelai Village to Bhavnagar to six laning in the State of Gujarat.")]
    h = template.sheet_hits(foreign)
    assert [x[0] for x in h] == ["title names another project"] and "Pipli" in h[0][1]
    odisha = [("A1", "Construction of new Six-lane Access Controlled Capital Region Ring Road from Rameswar (NH-16) to "
                     "Gobindpur (NH-55) package-I from Km. 0.000 to Km. 40+700 in the State of Odisha")]
    sigs = {x[0] for x in template.sheet_hits(odisha)}
    assert {"title names another project", "another state named (Odisha)"} <= sigs


def test_refs_text_counts_value_kinds():
    refs = ["ABS-Re wall!E11>D20", "Normative!C29>R5:range"]
    txt = template._refs_text(refs, {refs[0]: "text", refs[1]: "range"})
    assert "Read by 2 formula cells" in txt and "1 text" in txt and "1 range" in txt
    assert template._refs_text([], {}) == "No formula elsewhere in the workbook reads it."
