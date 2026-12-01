"""Rule library units: profile reconstruction, K, R, grade continuity, superelevation peers."""
from __future__ import annotations

from app.rules import geometric as G
from app.rules import irc


def _pvis():
    # +1 % for 500 m, crest to −1 % (L = 200 m), then a sag back to +0.5 % (L = 150 m)
    return [G.PVI(0, 100.0, None, 0.01),
            G.PVI(500, 105.0, 0.01, -0.01, "Crest", 200, 100, 80, "ISD", {"ISD": 70.4}),
            G.PVI(1000, 100.0, -0.01, 0.005, "Sag", 150, 100, 80, "HSD", {"HSD": 27.9}),
            G.PVI(1400, 102.0, 0.005, None)]


def test_profile_tangents_and_parabola():
    p = G.Profile(_pvis())
    assert abs(p.z(200) - 102.0) < 1e-9                     # on the first grade
    assert abs(p.z(400) - 104.0) < 1e-9                     # BVC of the crest
    # mid-curve: tangent elevation minus the offset A·L/8 = 0.02·200/8 = 0.5
    assert abs(p.z(500) - (105.0 - 0.5)) < 1e-9
    assert abs(p.z(600) - 104.0) < 1e-9                     # EVC back on the −1 % grade
    assert p.z(-1) is None and p.z(1401) is None


def test_rederive_residuals_in_mm():
    res = G.rederive(_pvis(), [(200, 102.003), (500, 104.5)])
    assert [round(r.mm, 3) for r in res] == [3.0, 0.0]


def test_k_checks_and_self_validation():
    pvis = _pvis()
    pvis[1].k = 60          # below 70.4 (ISD at 80 km/h)
    ks = G.k_checks(pvis)
    assert [r["ok"] for r in ks] == [False, True]
    n, diff = G.self_validate_k(ks)
    assert n == 2 and diff == []
    pvis[2].k_min_stated = {"HSD": 41.5}                   # the 100 km/h value on an 80 km/h curve
    assert len(G.self_validate_k(G.k_checks(pvis))[1]) == 1


def test_grade_continuity_flags_a_break():
    pvis = _pvis()
    assert all(g["ok"] for g in G.grade_continuity(pvis, 5e-5))
    pvis[2].g_in = -0.012
    assert [g["ok"] for g in G.grade_continuity(pvis, 5e-5)] == [True, False, True]


def test_r_checks():
    rs = G.r_checks([dict(radius=230, speed=80, stated_min=230), dict(radius=300, speed=100, stated_min=360)])
    assert [r["ok"] for r in rs] == [True, False] and G.self_validate_r(rs)[1] == []


def test_e_peer_groups():
    hips = [dict(station=s, label=str(s), radius=230.0, speed=80, e=e) for s, e in
            [(138724, "5"), (139865, "7"), (140112, "7")]] + [dict(station=1, label="1", radius=400.0, speed=80, e="5")]
    g = {(x["radius"], x["speed"]): x for x in G.e_peer_groups(hips)}
    assert not g[(230.0, 80)]["consistent"] and set(g[(230.0, 80)]["by_e"]) == {"5", "7"}
    assert g[(400.0, 80)]["consistent"]
    assert abs(irc.e_formula_pct(80, 230) - 12.37) < 0.01


def test_irc_tables():
    assert irc.k_min(100, "isd") == 135.0 and irc.k_min(80, "HSD") == 27.9 and irc.k_min(90, "SSD") is None
    assert irc.r_min(80) == 230.0 and irc.r_min(100) == 360.0
