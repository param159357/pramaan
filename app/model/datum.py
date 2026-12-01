"""Datum conversion through datum_map. Never compare chainages across datums directly.

The project runs two chainage systems (existing and design) offset by ~2,075–2,200 m.
Between anchors we interpolate linearly; outside the anchored span we return None.
Converted values carry an uncertainty equal to the spread of anchor offsets, so a
converted chainage is never treated as an exact (T1) match.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Anchor:
    src: int
    dst: int


class DatumMap:
    def __init__(self, rows: list[dict]):
        self._anchors: dict[tuple[str, str], list[Anchor]] = {}
        self.invariants: dict[tuple[str, str], int] = {}
        for r in rows:
            kind = r.get("kind") or "anchor"
            key = (r["from_datum"], r["to_datum"])
            if kind == "anchor":
                self._anchors.setdefault(key, []).append(Anchor(r["anchor_from"], r["anchor_to"]))
                rev = (r["to_datum"], r["from_datum"])
                self._anchors.setdefault(rev, []).append(Anchor(r["anchor_to"], r["anchor_from"]))
            elif kind == "sum_invariant":
                self.invariants[key] = r["anchor_from"]
        for v in self._anchors.values():
            v.sort(key=lambda a: a.src)

    @classmethod
    def load(cls, con: sqlite3.Connection, case_id: str) -> "DatumMap":
        rows = [dict(r) for r in con.execute(
            "SELECT kind, from_datum, to_datum, anchor_from, anchor_to FROM datum_map WHERE case_id=?",
            (case_id,))]
        return cls(rows)

    def convert(self, ch: int | None, from_datum: str, to_datum: str) -> int | None:
        if ch is None:
            return None
        if from_datum == to_datum:
            return ch
        anchors = self._anchors.get((from_datum, to_datum))
        if not anchors:
            return None
        if len(anchors) == 1:
            return None  # one anchor fixes an offset at a point only; do not extrapolate
        for a, b in zip(anchors, anchors[1:]):
            if a.src <= ch <= b.src:
                t = (ch - a.src) / (b.src - a.src)
                return int(round(a.dst + t * (b.dst - a.dst)))
        return None

    def uncertainty_m(self, from_datum: str, to_datum: str) -> int | None:
        anchors = self._anchors.get((from_datum, to_datum))
        if not anchors or len(anchors) < 2:
            return None
        offs = [a.dst - a.src for a in anchors]
        return max(offs) - min(offs)

    def check_sum_invariant(self, ch: int, reverse: int, datum: str) -> bool | None:
        k = self.invariants.get((datum, f"{datum}_REVERSE"))
        if k is None:
            return None
        return ch + reverse == k
