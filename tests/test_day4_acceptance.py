"""Day 4 acceptance (build plan §8).

Done when: DEMO 1 renders and reproduces 2,643 stations at max 3 mm; DEMO 3's
superelevation table renders. Plus the rule library: P-02 100/100, P-03 65 crests + 65 sags,
P-04 131/131, each rule validated against the consultant's stated minimum first.

Uses the Day 3 upload (Curve Report + both drawing sets). Skipped when samples/ is absent.
"""
from __future__ import annotations

import html
import json

import pytest


@pytest.fixture(scope="module")
def env(drawings_case):
    return drawings_case


def one(con, case_id, check_id, status):
    rows = con.execute("SELECT * FROM observations WHERE case_id=? AND check_id=? AND status=?",
                       (case_id, check_id, status)).fetchall()
    assert len(rows) == 1, (check_id, status, [r["title"] for r in rows])
    return rows[0]


def test_vcr_loaded_as_132_pvis(env):
    _, case_id, con, _ = env
    n = con.execute("SELECT COUNT(*) FROM entities WHERE case_id=? AND entity_type='PVI'", (case_id,)).fetchone()[0]
    assert n == 132


def test_p01_profile_rederived_2643_stations_max_3mm(env):
    _, case_id, con, _ = env
    o = one(con, case_id, "P-01", "pass")
    d = json.loads(o["detail"])
    assert d["stations"] == 2643 and d["over_5mm"] == 0 and d["max_abs_mm"] <= 3.0 and d["mean_abs_mm"] < 1.0
    assert o["datum"] == "DESIGN" and "2,643 stations" in o["title"]


def test_rule_library_passes(env):
    _, case_id, con, _ = env
    assert "100 of 100" in one(con, case_id, "P-02", "pass")["title"]
    assert "65 crests and 65 sags" in one(con, case_id, "P-03", "pass")["title"]
    assert "131 of 131" in one(con, case_id, "P-04", "pass")["title"]
    assert one(con, case_id, "P-14", "pass")
    rl = one(con, case_id, "RL-01", "pass")
    assert "K_min 127/127" in rl["title"] and "R_min 99/99" in rl["title"]
    # the one curve whose stated minimum belongs to another design speed is the report's own inconsistency
    i14 = one(con, case_id, "I-14", "finding")
    assert "132+243.59" in i14["summary"]


def test_r12_four_superelevation_groups(env):
    _, case_id, con, _ = env
    o = one(con, case_id, "R-12", "finding")
    assert o["priority"] == "CRITICAL" and o["datum"] == "DESIGN"
    g = {x["radius"]: x for x in json.loads(o["detail"])["groups"]}
    assert set(g) == {"230 m", "250 m", "301 m", "350 m"}
    assert g["230 m"]["e_on_the_drawings"].startswith("5.0% at 138+724.65 — but 7.0% at 139+865.11, 140+112.32, 143+839.92")
    assert g["230 m"]["project_minimum_radius"] == "yes"
    assert "5.0% at 141+967.70, 143+250.15" in g["250 m"]["e_on_the_drawings"]
    assert g["301 m"]["e_on_the_drawings"].startswith("7.0% at 125+197.98")
    assert g["350 m"]["e_on_the_drawings"].startswith("5.0% at 124+680.41")
    ev = json.loads(o["evidence"])
    assert ev and all(e["bbox"] and e["page_no"] for e in ev)


def test_t04_minimum_radius_receives_lower_e(env):
    _, case_id, con, _ = env
    o = one(con, case_id, "T-04", "finding")
    assert o["priority"] == "CRITICAL" and "R = 230 m" in o["title"] and "138+724.65" in o["title"]


def test_geometry_page_renders_demo1_and_demo3(env):
    client, case_id, con, _ = env
    r = client.get(f"/cases/{case_id}/geometry")
    assert r.status_code == 200
    page = html.unescape(r.text)
    assert 'id="ch-overlay"' in page and 'id="ch-residual"' in page and "2,643" in page
    assert "+5 mm limit" in page and "138+724.65" in page and "project minimum radius" in page
    assert "loss" not in page.lower()
    csv = client.get(f"/cases/{case_id}/profile.csv").text.splitlines()
    assert csv[0].startswith("chainage_m,datum") and len(csv) == 2644 and ",DESIGN," in csv[1]


def test_p17_superelevation_within_7pct_on_every_drawing_value(env):
    _, case_id, con, _ = env
    o = one(con, case_id, "P-17", "pass")
    assert "7% maximum" in o["title"]


def test_p17_catches_9pct_on_a_curve_with_no_peer(env):
    """R-12 needs a peer; P-17 does not. A lone 9% curve is caught by P-17 alone."""
    import sqlite3

    from app.validate import geometry
    from app.validate.data import doc_labels
    _, case_id, con, _ = env
    mem = sqlite3.connect(":memory:")
    mem.row_factory = sqlite3.Row
    con.backup(mem)
    # one value raised to 9%: R-12 is not needed for P-17 to see it
    rows = mem.execute("SELECT a.assertion_id FROM assertions a WHERE a.case_id=? AND "
                       "a.attribute='superelevation_pct' AND a.value_norm='5'", (case_id,)).fetchall()
    assert rows
    mem.execute("UPDATE assertions SET value_raw='9.0', value_norm='9' WHERE assertion_id=?", (rows[0]["assertion_id"],))
    obs = geometry.superelevation_max(mem, case_id, doc_labels(mem, case_id))
    assert [o.status for o in obs] == ["finding"]
    assert "9% at HIP" in obs[0].title and obs[0].detail["limit_pct"] == 7.0
