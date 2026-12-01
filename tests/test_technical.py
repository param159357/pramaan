"""Technical checks T-01 … T-09, P-16 and the three NHAI fields — logic on synthetic data, no samples needed.

Each check gets the case that must be reported and the look-alike that must not: the innocent explanation
is the part that keeps a finding true.
"""
from __future__ import annotations

import json

import pytest

from app import db
from app.observe import guidance as G
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation
from app.validate import errors, schedule_d, template, units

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


# ---- the three fields -------------------------------------------------------------------------

def test_severity_follows_priority_and_never_confidence():
    o = Observation(check_id="R-12", family="t", status=FINDING, title="x", summary="y",
                    impact=P.SAFETY_CRITICAL, evidence=[dict(confidence=0.3)]).finalize()
    assert (o["priority"], o["severity"]) == ("CRITICAL", "CRITICAL")
    assert o["code_clause"] and o["suggested_action"]
    o = Observation(check_id="ZZ-99", family="t", status=FINDING, title="x", summary="y",
                    base_priority=P.INFO).finalize()
    assert o["severity"] == "ADVISORY" and o["suggested_action"] == G.DEFAULT_ACTION and o["code_clause"] is None


def test_a_pass_carries_no_severity_or_action():
    o = Observation(check_id="T-08", family="t", status=PASS, title="x", summary="y").finalize()
    assert o["severity"] is None and o["suggested_action"] is None


def test_explicit_severity_wins_and_is_validated():
    o = Observation(check_id="T-01", family="t", status=FINDING, title="x", summary="y",
                    base_priority=P.MINOR, severity=G.CRITICAL).finalize()
    assert o["severity"] == "CRITICAL"
    with pytest.raises(ValueError):
        Observation(check_id="T-01", family="t", status=FINDING, title="x", summary="y", severity="HIGH").finalize()


# ---- T-07 units -------------------------------------------------------------------------------

TIE = """Table 7-12 Design of Tie Bars for Longitudinal Joints
2 Diameter of Tie bar d 12 mm
3 Density of Concrete W 24000 N/m3
7 Area of steel bar per unit length As 195.750 mm2/m
8 Cross Sectional Area of Tie Bar Acs 113.097 mm3
"""
DOWEL = """3 Diameter of Dowel bar b 32 mm
7 Moment of Inertia of Dowel Bar I 51471.85 mm2
8 K - Value K 415000 MPa/m
2 K Value of Sub grade 55 MPa
Elastic Modulus of Concrete, Ec (MPa) 30000
Unit weight of Concrete, kN/m3 24
"""


def test_unit_dimensions():
    assert units.dims("mm2") == (2, 0) and units.dims("mm³") == (3, 0) and units.dims("mm2/m") == (1, 0)
    assert units.dims("MPa") == (-2, 1) and units.dims("MPa/m") == (-3, 1) and units.dims("N/mm2") == (-2, 1)
    assert units.dims("kN/m3") == (-3, 1) and units.dims("furlongs") is None


def test_wrong_labels_flagged_right_labels_left_alone():
    bad = {(r["quantity"], r["unit"]) for r in units.scan_page(TIE + DOWEL) if not r["ok"]}
    assert bad == {("area", "mm3"), ("moment of inertia", "mm2"), ("modulus of subgrade reaction", "MPa")}
    ok = {r["unit"] for r in units.scan_page(TIE + DOWEL) if r["ok"]}
    assert {"mm2/m", "N/m3", "MPa/m", "kN/m3"} <= ok


def test_traffic_volume_is_not_geometry():
    assert units.scan_page("Peak hour traffic volume at Ch 120 1450 m") == []


def test_value_recomputed_from_bar_diameter():
    assert "π·12²/4" in units.recompute("area", 113.097, TIE, "Cross Sectional Area of Tie Bar Acs")
    assert "π·32⁴/64" in units.recompute("moment of inertia", 51471.85, DOWEL, "Moment of Inertia of Dowel Bar I")
    assert units.recompute("area", 99.0, TIE, "Cross Sectional Area of Tie Bar Acs") is None


def test_t07_one_finding_per_document(con):
    add_doc(con, "pav", "PAVEMENT", {55: DOWEL, 58: TIE}, label="Pavement Design Report")
    obs = [o.finalize() for o in units.run(con, CASE)]
    assert [o["status"] for o in obs] == ["finding"]
    assert "Acs in mm3" in obs[0]["title"] and "the value is right, the label is wrong" in obs[0]["summary"]


# ---- T-01 manual -----------------------------------------------------------------------------

P1 = ("2. The Project Highway shall conform to\na) Manual of Specifications and Standards for Two Laning with Paved "
      "Shoulder of\nHighways by the Indian Roads Congress - IRC: SP: 73 - 2018 referred to herein\nas the manual.\n"
      "Upgradation of Existing 2-Lane to 4-Lane of X Section")
P2 = ("Annexure - I\n(a) The Manual of Specifications and Standards for Four Laning of Highways (IRC:\nSP:84-2019), "
      "referred to as Manual.\nThe Manual shall apply.")


def test_t01_two_manuals_is_critical(con):
    add_doc(con, "sd", "SCHEDULE_D", {1: P1, 2: P2}, label="Schedule D")
    o = schedule_d.manual_definitions(con, CASE)[0].finalize()
    assert o["status"] == "finding" and o["severity"] == "CRITICAL"
    assert "IRC:SP:73 (two-laning)" in o["title"] and "IRC:SP:84 governs" in o["title"]
    assert "referred to herein as the manual" in o["summary"] and "referred to as Manual" in o["summary"]


def test_t01_one_manual_passes(con):
    add_doc(con, "sd", "SCHEDULE_D", {1: P1.replace("Two Laning", "Four Laning").replace("73 - 2018", "84 - 2019"),
                                      2: P2}, label="Schedule D")
    assert schedule_d.manual_definitions(con, CASE)[0].status == PASS


# ---- T-03 / T-08 datum and declared sections ------------------------------------------------

def _curve(no, s, e, v, r=500.0, rmin=None):
    return dict(no=str(no), start=s, end=e, pi=(s + e) / 2, v=v, R=r, rmin=rmin or (230.0 if v == 80 else 360.0),
                attrs={"design_speed": dict(doc_id="cr", doc="Curve Report", sheet="HCR", cell=f"M{no}",
                                            value_raw=f"{v} km/h", confidence=1.0)})


SECS = [dict(sr=1, frm=120_000, to=121_000, length=1000, speed=80, ev=None),
        dict(sr=2, frm=130_000, to=131_000, length=1000, speed=80, ev=None)]


def test_datum_decided_from_the_curves(con):
    cs = [_curve(1, 120_100, 120_300, 80), _curve(2, 130_200, 130_400, 80), _curve(3, 125_000, 125_200, 100),
          _curve(4, 122_000, 122_100, 100)]
    datum, scores = schedule_d.decide_datum(con, CASE, SECS, cs)
    assert datum == "DESIGN" and scores["DESIGN"]["fast_overlapping"] == 0


def test_datum_refused_when_neither_reading_is_clearly_better(con):
    cs = [_curve(1, 125_000, 125_200, 80), _curve(2, 126_000, 126_200, 100)]   # nothing explains anything
    assert schedule_d.decide_datum(con, CASE, SECS, cs)[0] is None


def test_t03_groups_undeclared_slow_curves(con):
    cs = [_curve(1, 120_100, 120_300, 80), _curve(2, 124_000, 124_100, 80), _curve(3, 124_300, 124_500, 80),
          _curve(4, 126_000, 126_200, 100), _curve(5, 127_000, 127_050, 80)]
    o = schedule_d.undeclared_stretches(con, CASE, SECS, cs, "DESIGN",
                                        {"DESIGN": dict(slow_inside=1, slow_total=4, fast_overlapping=0, fast_total=1)})[0]
    d = o.finalize()
    assert d["status"] == "finding" and d["title"].startswith("2 stretches, 550 m")   # 124+000–124+500, 127+000–127+050
    assert "R ≥ 360 m" in d["summary"]                                                # the honest caveat


def test_t08_improvement_at_100_is_not_a_finding(con, monkeypatch):
    imps = [dict(sr="01", frm=120_200, to=120_400, kind="Sharp Curve", remark="", ev=dict(doc_id="sb")),
            dict(sr="02", frm=128_000, to=128_200, kind="Sharp Curve", remark="", ev=dict(doc_id="sb"))]
    monkeypatch.setattr(schedule_d, "improvements", lambda con, case: imps)
    cs = [_curve(1, 120_250, 120_350, 80), _curve(2, 128_050, 128_150, 100, r=400)]
    o = schedule_d.improvements_vs_deviation(con, CASE, SECS, cs, "DESIGN")[0].finalize()
    assert o["status"] == "pass" and "1 of 2" in o["title"] and "100 km/h" in o["summary"]
    cs[1] = _curve(2, 128_050, 128_150, 80, r=250)
    o = schedule_d.improvements_vs_deviation(con, CASE, SECS, cs, "DESIGN")[0].finalize()
    assert o["status"] == "finding" and "128+000–128+200" in o["title"]


# ---- T-06 vs TPL-01 ---------------------------------------------------------------------------

def test_t06_technical_range_vs_template_title(con):
    add_doc(con, "pav", "PAVEMENT", {23: "The crust was measured along the project stretch from Ch. 180+000 to "
                                         "Ch. 265+500. The thickness ranges from 110 mm."}, label="Pavement Design Report")
    add_doc(con, "ppt", "PATSC", {1: "4-L+PS of Bijni to Mandi section from existing Km 202.815 to Km 208.000 of "
                                     "NH-20 (New NH-154)"}, kind="pptx", label="PATSC presentation")
    by = {}
    for o in template.run(con, CASE):
        by.setdefault(o.check_id, []).append(o.finalize())
    assert len(by["T-06"]) == 1 and "180+000" in by["T-06"][0]["title"] and by["T-06"][0]["family"] == "technical"
    assert len(by["TPL-01"]) == 1 and "PATSC" in by["TPL-01"][0]["title"]


# ---- T-09 errors ------------------------------------------------------------------------------

def test_t09_counts_by_type(con):
    add_doc(con, "cr", "CURVE_REPORT", {}, kind="xlsx", label="Curve Report")
    cells = [dict(cell=f"L{i}", value="#N/A") for i in range(10, 61)] + [dict(cell="F3", value="#VALUE!")]
    con.execute("INSERT INTO sheets(doc_id, sheet, sheet_index, n_error, error_cells) VALUES (?,?,?,?,?)",
                ("cr", "REF1", 0, len(cells), json.dumps(cells)))
    con.commit()
    o = errors.run(con, CASE)[0].finalize()
    assert o["title"].startswith("52 live error cells in Curve Report (#N/A ×51, #VALUE! ×1)")
    assert o["severity"] == "MINOR"          # no header read (no file) → not shown to be priced


def test_t09_priced_header_raises_severity(monkeypatch, con):
    add_doc(con, "ce", "COST", {}, kind="xlsx", label="Cost Estimate")
    cells = [dict(cell=f"V{i}", value="#REF!") for i in range(6, 20)]
    con.execute("INSERT INTO sheets(doc_id, sheet, sheet_index, n_error, error_cells) VALUES (?,?,?,?,?)",
                ("ce", "CD Works", 0, len(cells), json.dumps(cells)))
    con.commit()
    monkeypatch.setattr(errors, "column_headers", lambda path, wanted: {("CD Works", "V"): "Amount (Rs.)"})
    o = errors.run(con, CASE)[0].finalize()
    assert o["severity"] == "MAJOR" and "Amount (Rs.)" in o["summary"]


def test_no_backspace_characters_in_sources():
    """A shell-escaped \\b once became a literal backspace inside a regex; guard against it."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for p in list((root / "app").rglob("*.py")) + [root / "docs" / "EXPECTED.yaml"]:
        assert "\x08" not in p.read_text(encoding="utf-8"), p
