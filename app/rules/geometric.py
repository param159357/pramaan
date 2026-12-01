"""Geometric rules. Pure functions over plain records; the checks in validate/geometry.py
feed them from the model and turn their results into observations.

The vertical profile is rebuilt from the PVIs alone: straight grades between PVIs and a
symmetric parabola of length L centred on each PVI,

    z(x) = z_BVC + g1·(x − BVC) + (g2 − g1)/(2L)·(x − BVC)²,   BVC = PVI − L/2.

Nothing from the drawings enters the computation, so agreement with the drawn FRL is an
independent confirmation of both documents (DEMO 1).
"""
from __future__ import annotations

import bisect
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.rules import irc


@dataclass
class PVI:
    station: float
    elevation: float
    g_in: float | None
    g_out: float | None
    curve_type: str | None = None       # 'Crest' | 'Sag' | None (start / end)
    length: float = 0.0
    k: float | None = None
    speed: int | None = None
    sight: str | None = None            # 'ISD' | 'SSD' | 'OSD' | 'HSD'
    k_min_stated: dict[str, float] = field(default_factory=dict)   # sight → K stated by the report
    ref: Any = None                     # caller's handle (evidence)


class Profile:
    def __init__(self, pvis: list[PVI]):
        self.p = sorted(pvis, key=lambda v: v.station)
        self.s = [v.station for v in self.p]

    @property
    def extent(self) -> tuple[float, float]:
        return self.s[0], self.s[-1]

    def z(self, x: float) -> float | None:
        if not self.s[0] <= x <= self.s[-1]:
            return None
        i = bisect.bisect_right(self.s, x) - 1
        for v in self.p[max(0, i - 1): i + 2]:
            if v.length and abs(x - v.station) <= v.length / 2:
                b = v.station - v.length / 2
                zb = v.elevation - v.g_in * v.length / 2
                return zb + v.g_in * (x - b) + (v.g_out - v.g_in) / (2 * v.length) * (x - b) ** 2
        i = min(i, len(self.p) - 2)
        a, c = self.p[i], self.p[i + 1]
        g = (c.elevation - a.elevation) / (c.station - a.station)
        return a.elevation + g * (x - a.station)


@dataclass
class Residual:
    chainage: int
    drawn: float
    computed: float

    @property
    def mm(self) -> float:
        return (self.drawn - self.computed) * 1000


def rederive(pvis: list[PVI], drawn: list[tuple[int, float]]) -> list[Residual]:
    prof = Profile(pvis)
    out = []
    for ch, z in drawn:
        c = prof.z(ch)
        if c is not None:
            out.append(Residual(ch, z, c))
    return out


def grade_continuity(pvis: list[PVI], tol: float) -> list[dict]:
    """Each interval between PVIs: g_out of one = g_in of the next = Δz / Δs (within tol)."""
    p = sorted(pvis, key=lambda v: v.station)
    out = []
    for a, b in zip(p, p[1:]):
        chord = (b.elevation - a.elevation) / (b.station - a.station)
        stated_out = a.g_out if a.g_out is not None else None
        stated_in = b.g_in
        dev = max(abs(chord - g) for g in (stated_out, stated_in) if g is not None) \
            if stated_out is not None or stated_in is not None else None
        ok = (stated_out is not None and stated_in is not None and abs(stated_out - stated_in) <= 1e-9
              and dev is not None and dev <= tol)
        out.append(dict(frm=a.station, to=b.station, grade=stated_in, chord=round(chord, 6),
                        deviation=None if dev is None else round(dev, 7), ok=ok, a=a, b=b))
    return out


def k_checks(pvis: list[PVI]) -> list[dict]:
    """K against IRC:SP:23 for the sight distance the report says it followed."""
    out = []
    for v in pvis:
        if not v.curve_type or v.k is None or v.speed is None:
            continue
        sight = (v.sight or ("HSD" if v.curve_type == "Sag" else "SSD")).upper()
        kmin = irc.k_min(v.speed, sight)
        out.append(dict(pvi=v, sight=sight, k_min=kmin, ok=kmin is not None and v.k >= kmin - 1e-9,
                        stated=v.k_min_stated.get(sight)))
    return out


def r_checks(curves: list[dict]) -> list[dict]:
    """curves: dicts with radius, speed, stated_min (or None), ref."""
    out = []
    for c in curves:
        rmin = irc.r_min(c["speed"])
        out.append(dict(c, r_min=rmin, ok=rmin is not None and c["radius"] >= rmin - 1e-9))
    return out


def self_validate_k(results: list[dict]) -> tuple[int, list[dict]]:
    """How many curves state a minimum K, and where the rule's K_min differs from it."""
    stated = [r for r in results if r["stated"] is not None]
    return len(stated), [r for r in stated if abs(r["stated"] - r["k_min"]) > 1e-6]


def self_validate_r(results: list[dict]) -> tuple[int, list[dict]]:
    stated = [r for r in results if r.get("stated_min") is not None]
    return len(stated), [r for r in stated if r["r_min"] is None or abs(r["stated_min"] - r["r_min"]) > 1e-6]


def e_peer_groups(hips: list[dict]) -> list[dict]:
    """hips: dicts with station, radius, speed, e (as printed: '5', '7', 'NC'), ref.
    Groups by (radius, speed); a group is inconsistent when its members carry different e."""
    groups: dict[tuple[float, int], list[dict]] = defaultdict(list)
    for h in hips:
        groups[(h["radius"], h["speed"])].append(h)
    out = []
    for (r, v), members in sorted(groups.items()):
        by_e: dict[str, list[dict]] = defaultdict(list)
        for m in sorted(members, key=lambda m: m["station"]):
            by_e[m["e"]].append(m)
        out.append(dict(radius=r, speed=v, members=members, by_e=dict(by_e), consistent=len(by_e) == 1,
                        e_formula=irc.e_formula_pct(v, r)))
    return out
