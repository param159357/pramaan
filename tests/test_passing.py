"""P-09 … P-12 building blocks, the KMZ reader and the doc-id determinism fix."""
from __future__ import annotations

import pytest

from tests.conftest import ROOT

from app.ingest.measurement import is_column_numbering
from app.ingest.pdf import to_number
from app.validate.passing import haversine, signage_sections

KMZ = ROOT / "samples" / "NH-753B Alignment R11.kmz"


def test_column_numbering_rows_with_a_gap():
    assert is_column_numbering({1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 7: 7, 8: 8})    # Abs-Furniture: 'Per' unnumbered
    assert is_column_numbering({1: 1, 2: 2, 3: 3})
    assert not is_column_numbering({1: 1, 2: 7336, 3: 41837208})             # a real priced row
    assert not is_column_numbering({1: 2, 2: 3, 3: 4})


def test_currency_prefix_is_not_part_of_the_number():
    assert to_number("Rs. 2,35,65,25,539") == 2_356_525_539
    assert to_number("₹ 1,000") == 1000
    assert to_number("Rs") is None


PAGE = """Sr.
Road Signs Number Remarks
I Mandatory/Regulatory - (120 cm Circular)
At Minor
1 Stop signs - (90 cm Octagon) 68
3 U Turn Prohibitory sign 34
5 No Parking signs (120 cm Circular) 128
way) 100m c/c & At
Every 5 KM
28 34
9 Vehicle Control signs
Total: 264
III Chevron Signs -
1 Single Chevron 400 IRC:67-2022 Table
15.65
2 Double Chevron 150
Total: 550
"""


def test_signage_sections_sum_rows_not_remarks():
    secs = signage_sections([(6, PAGE)])
    assert [(s["total"], sum(r["count"] for r in s["rows"])) for s in secs] == [(264, 264), (550, 550)]


def test_signage_change_is_caught():
    secs = signage_sections([(6, PAGE.replace("U Turn Prohibitory sign 34", "U Turn Prohibitory sign 35"))])
    assert sum(r["count"] for r in secs[0]["rows"]) != secs[0]["total"]


def test_haversine_100m_step():
    assert abs(haversine(73.0, 21.5, 73.0, 21.5 + 100 / 111_195.08) - 100) < 0.01


def test_kmz_markers():
    if not KMZ.exists():
        pytest.skip("sample KMZ not present")
    from app.ingest.kmz import read_kmz
    res = read_kmz(str(KMZ))
    assert len(res.markers) == 564
    assert (res.markers[0].name, res.markers[-1].name) == ("116+670", "172+898")
    assert all(b.chainage > a.chainage for a, b in zip(res.markers, res.markers[1:]))


def test_doc_id_is_stable_across_databases(tmp_path):
    from app import db
    from app.model import store
    ids = []
    for n in (1, 2):
        p = tmp_path / f"{n}.db"
        db.init_db(p)
        con = db.connect(p)
        store.create_case(con, "x", case_id="NH753B")
        f = tmp_path / "Schedule B (NH-753B).pdf"
        f.write_bytes(b"%PDF-1.4")
        ids.append((store.add_document(con, "NH753B", f, f.name), store.add_document(con, "NH753B", f, f.name)))
    assert ids[0] == ids[1]                      # same case + filename → same id in a fresh database
    assert ids[0][0] != ids[0][1]                # a second upload of the same name is still distinct


# ---- A-02 column type ---------------------------------------------------------------------------

def test_column_type_decides_tolerance_not_a_threshold():
    from app.validate.arithmetic import column_type, tolerance
    assert column_type("total_pcu_towards_a_entry_b_a") == "DERIVED"
    assert column_type("annual_average_daily_traffic_atcc_02_no_of_vehicle") == "DERIVED"
    assert column_type("at_ch_137_800_nos_of_vehicles",
                       "Table 2-1 Summary of Annual Average Daily Traffic (AADT) on the Project Stretch") == "DERIVED"
    assert column_type("nos_of_trees") == "EXACT"            # Schedule C 4,051 vs 4,050 must survive
    assert column_type("total_length_m") == "EXACT"
    assert tolerance("DERIVED", 8) == 4.0
    assert tolerance("EXACT", 69) < 1e-3


def test_labelled_totals_that_are_not_column_sums():
    from app.validate.arithmetic import _measures, _qualified
    assert _qualified("Total CVPD") and _qualified("Total PCU")
    assert not _qualified("Total Traffic")
    assert not _qualified("Total Nos. of Vehicle : Total PCU :")   # count and PCU columns side by side
    assert _measures("Total PCU :", "total_pcu_from_b_exit_b_a")      # closes its own PCU column
    assert not _measures("Total PCU", "at_ch_137_800_nos_of_vehicles")


# ---- TPL-01 state context, T-10 sentence, C-01 serial column ------------------------------------

def test_state_names_that_are_not_residual_text():
    from app.validate.template import scan
    title = ("Consultancy Services for (i) NH-753B and (ii) Upgradation of existing 2-lane to 4-lane of "
             "Padhi- Dahod section of NH-113 in Gujarat & Rajasthan PAVEMENT DESIGN REPORT")
    assert not [h for h in scan(title) if "state" in h[0]]
    od = "\n".join(f"Bharuch Zone-4 Coal 2 AXLE Nijhar Zone-{i} Ankleshwar Zone-3" for i in range(4)) + \
         "\nChemical tank MAV Odisha Zone-1 Ankleshwar Zone-3"
    assert not [h for h in scan(od) if "state" in h[0]]
    growth = ("the future traffic has been forecasted using transport demand elasticity approach by regression "
              "of vehicles of Assam with respect to socio-economic parameters viz. NSDP, PCI and Population growth.")
    assert not [h for h in scan(growth) if "state" in h[0]]               # T-10's, not TPL-01's
    assert [h for h in scan("This bridge design follows the Kerala PWD standard.") if "state" in h[0]]


def test_growth_sentence_survives_viz():
    from app.validate.traffic import _sentence
    t = ("Long term forecasting is required. The traffic has been forecasted by regression of vehicles of Assam "
         "with respect to parameters viz. NSDP, PCI and Population growth. From this analysis growth rate is 5%.")
    i = t.find("Assam")
    assert _sentence(t, i, i + 5)[2].endswith("viz. NSDP, PCI and Population growth.")


def test_serial_column_needs_a_serial_header():
    from app.validate.completeness import SERIAL_HEAD_RE
    for h in ("Sr. No.", "S. No.", "Sl No", "Item No.", "Sr. No. b"):
        assert SERIAL_HEAD_RE.search(h), h
    for h in ("Description", "2. Description of Project Facilities", "Number"):
        assert not SERIAL_HEAD_RE.search(h), h
