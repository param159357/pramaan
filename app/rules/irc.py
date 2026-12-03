"""Codes as code: the IRC constants the geometric rules use, each with its source.

These values are written here, not read from the DPR. Where the consultant's Curve Report
states the minimum it designed to, the rule's value is checked against that statement
before any curve is judged (`geometric.self_validate`) — a rule that disagrees with the
consultant's own minimum is reported, never silently applied.

Terrain: plain and rolling (Schedule D and the Curve Report: 'Plain & Rolling').
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    rule_id: str
    title: str
    source: str
    validated_against: str | None   # the consultant's statement it is checked against, if any


# Minimum K (m per % grade change) for vertical curves — IRC:SP:23, by design speed (km/h).
# Summit: stopping (SSD), intermediate (ISD), overtaking (OSD). Valley: headlight (HSD).
K_MIN = {
    20: dict(SSD=0.9, ISD=1.7, OSD=None, HSD=1.8),
    25: dict(SSD=1.4, ISD=2.6, OSD=None, HSD=2.6),
    30: dict(SSD=2.0, ISD=3.8, OSD=None, HSD=3.5),
    35: dict(SSD=3.6, ISD=6.7, OSD=None, HSD=5.5),
    40: dict(SSD=4.6, ISD=8.4, OSD=28.4, HSD=6.6),
    50: dict(SSD=8.2, ISD=15.0, OSD=57.5, HSD=10.0),
    60: dict(SSD=14.5, ISD=26.7, OSD=93.7, HSD=14.9),
    65: dict(SSD=18.4, ISD=33.8, OSD=120.4, HSD=17.4),
    80: dict(SSD=38.4, ISD=70.4, OSD=230.1, HSD=27.9),
    100: dict(SSD=73.6, ISD=135.0, OSD=426.7, HSD=41.5),
}

# Absolute minimum radius of horizontal curves, plain and rolling terrain (m), by design speed.
R_MIN_ABS = {100: 360.0, 80: 230.0}

# Gradients, plain and rolling terrain: ruling 2.5 % (1 in 40), limiting 3.3 % (1 in 30).
GRADE_RULING = 1 / 40
GRADE_LIMITING = 1 / 30

# Superelevation: e = V² / (225 R), V in km/h, R in m — the IRC formula for 75 % of the design
# speed with no friction. Below the camber the section stays normal camber (NC).
E_MAX_PCT = 7.0
CAMBER_PCT = 2.5

RULES = {
    "K_MIN": Rule("K_MIN", "Vertical curve K ≥ K_min for the sight distance followed",
                  "IRC:SP:23 minimum K by design speed", "Curve Report 'VCR DATA' minimum K per curve"),
    "R_MIN": Rule("R_MIN", "Horizontal radius ≥ absolute minimum for the design speed",
                  "IRC:SP:73 / SP:84 plain & rolling, absolute minimum radius",
                  "Curve Report 'HCR Data' Minimum Radius per curve"),
    "GRADE": Rule("GRADE", "Gradient ≤ limiting gradient (ruling gradient reported)",
                  "IRC:SP:73 / SP:84 plain & rolling: ruling 2.5 %, limiting 3.3 %", None),
    "E_MAX": Rule("E_MAX", "Superelevation ≤ the maximum for the terrain",
                  "IRC:SP:84-2019 superelevation, plain & rolling: maximum 7 %", None),
    "E_PEER": Rule("E_PEER", "Identical radius and design speed receive identical superelevation",
                   "consistency: no code constant", None),
}


def k_min(speed_kmph: int, sight: str) -> float | None:
    row = K_MIN.get(int(speed_kmph))
    return None if row is None else row.get(sight.upper())


def r_min(speed_kmph: int) -> float | None:
    return R_MIN_ABS.get(int(speed_kmph))


def e_formula_pct(speed_kmph: float, radius_m: float) -> float:
    """V²/225R in percent, uncapped."""
    return speed_kmph ** 2 / (225 * radius_m) * 100
