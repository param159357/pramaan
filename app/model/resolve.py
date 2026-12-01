"""Tiered entity resolution, T1–T4.

T1  exact composite identity: same type, same chainage (same datum), or same local id
T2  same type, chainage within tolerance (point ±15 m; interval ends ±5 m)
T3  same family (e.g. VUP ≈ LVUP ≈ flyover), chainage within ±30 m
T4  fuzzy label match (rapidfuzz ≥ 85) within ±100 m, same family or unknown type

Invariants:
- two rows of the same table are never merged — a table enumerates distinct things;
- a chainage reached through datum conversion is never a T1 match;
- side-block items (label/value pairs beside a table) merge on label by T1 only.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from app import config
from app.ingest.load import SourceRecord
from app.model.identity import entity_key
from app.model.normalise import STRUCTURE_VOCAB, family_of, norm_text

POINTLESS = {"STATION"}  # families where T3/T4 never apply (dense regular grids)
MIN_DISCRIMINATING_CHARS = 4


def discriminating_label(label: str | None) -> str | None:
    """The label with structure-type words removed. 'Box Culvert' alone says nothing about
    *which* box culvert, so it must never drive a fuzzy match."""
    if not label:
        return None
    s = norm_text(label)
    for pat, _ in STRUCTURE_VOCAB:
        s = pat.sub(" ", s)
    s = norm_text(s)
    return s if len(s) >= MIN_DISCRIMINATING_CHARS else None


@dataclass
class Entity:
    key: str
    entity_type: str
    family: str
    section: str | None
    datum: str | None
    ch_from: int | None
    ch_to: int | None
    local_id: str | None
    label: str | None
    tables: set[str] = field(default_factory=set)
    records: list[str] = field(default_factory=list)


@dataclass
class Resolution:
    record_id: str
    entity_key: str
    tier: str
    score: float
    reason: str


class Resolver:
    def __init__(self, project: str = config.PROJECT_CODE, alignment: str = config.DEFAULT_ALIGNMENT,
                 tiers: tuple[str, ...] = config.RESOLUTION_TIERS):
        self.tiers = set(tiers)
        self.project = project
        self.alignment = alignment
        self.entities: dict[str, Entity] = {}
        self._by_type_ch: dict[tuple[str, str | None, int], list[str]] = {}
        self._by_type_id: dict[tuple[str, str], list[str]] = {}
        self._sorted_type: dict[str, list[tuple[int, str]]] = {}
        self._sorted_family: dict[str, list[tuple[int, str]]] = {}
        self._intervals: dict[tuple[str, str | None, int, int], list[str]] = {}

    # -- helpers -----------------------------------------------------------
    def _can_join(self, e: Entity, r: SourceRecord) -> bool:
        return r.table_id not in e.tables or r.kind == "side"

    def _near(self, index: list[tuple[int, str]], ch: int, tol: int) -> list[tuple[int, str]]:
        lo = bisect.bisect_left(index, (ch - tol, ""))
        hi = bisect.bisect_right(index, (ch + tol, "￿"))
        return sorted(index[lo:hi], key=lambda t: (abs(t[0] - ch), t[1]))

    def _new(self, r: SourceRecord) -> Entity:
        base = entity_key(self.project, self.alignment, r.section, r.entity_type,
                          r.ch_from, r.ch_to, None if r.ch_from is not None else r.local_id)
        key, n = base, 1
        while key in self.entities:
            n += 1
            key = f"{base}~{n}"
        e = Entity(key, r.entity_type, family_of(r.entity_type), r.section, r.datum,
                   r.ch_from, r.ch_to, r.local_id, r.label)
        self.entities[key] = e
        if r.ch_from is not None and r.ch_to is not None and r.ch_to != r.ch_from:
            self._intervals.setdefault((r.entity_type, r.section, r.ch_from, r.ch_to), []).append(key)
        elif r.ch_from is not None:
            self._by_type_ch.setdefault((r.entity_type, r.section, r.ch_from), []).append(key)
            bisect.insort(self._sorted_type.setdefault(r.entity_type, []), (r.ch_from, key))
            bisect.insort(self._sorted_family.setdefault(e.family, []), (r.ch_from, key))
        elif r.local_id is not None:
            self._by_type_id.setdefault((r.entity_type, r.local_id.lower()), []).append(key)
        return e

    def _attach(self, e: Entity, r: SourceRecord, tier: str, score: float, reason: str) -> Resolution:
        e.tables.add(r.table_id)
        e.records.append(r.record_id)
        return Resolution(r.record_id, e.key, tier, score, reason)

    # -- the tiers ---------------------------------------------------------
    def resolve(self, r: SourceRecord) -> Resolution:
        ch = r.ch_from
        is_interval = ch is not None and r.ch_to is not None and r.ch_to != ch

        if is_interval:
            for k in self._intervals.get((r.entity_type, r.section, ch, r.ch_to), []):
                e = self.entities[k]
                if self._can_join(e, r) and not r.converted:
                    return self._attach(e, r, "T1", 1.0, "same type and interval")
            for (et, sec, a, b), keys in (self._intervals.items() if "T2" in self.tiers else []):
                if et == r.entity_type and sec == r.section and abs(a - ch) <= config.INTERVAL_T2_TOL_M \
                        and abs(b - r.ch_to) <= config.INTERVAL_T2_TOL_M:
                    for k in keys:
                        e = self.entities[k]
                        if self._can_join(e, r):
                            d = max(abs(a - ch), abs(b - r.ch_to))
                            return self._attach(e, r, "T2", round(0.95 - 0.1 * d / config.INTERVAL_T2_TOL_M, 3),
                                                f"interval ends within {d} m")
            e = self._new(r)
            return self._attach(e, r, "NEW", 1.0, "no match")

        if ch is not None:
            fam = family_of(r.entity_type)
            if not r.converted:
                for k in self._by_type_ch.get((r.entity_type, r.section, ch), []):
                    e = self.entities[k]
                    if self._can_join(e, r):
                        return self._attach(e, r, "T1", 1.0, "same type and chainage")
            # Outside the project extent the chainage system is not established (e.g. the
            # 'Minor Bridge (2)' sheet holds reverse chainage under a 'Design Chainage' header),
            # so nearness means nothing there: exact identity only.
            lo, hi = config.PROJECT_EXTENT_DESIGN
            in_extent = r.datum == config.DATUM_DESIGN and lo <= ch <= hi
            if fam not in POINTLESS and in_extent and "T2" in self.tiers:
                for c, k in self._near(self._sorted_type.get(r.entity_type, []), ch, config.T2_POINT_TOL_M):
                    e = self.entities[k]
                    if e.section == r.section and self._can_join(e, r):
                        d = abs(c - ch)
                        s = round(0.95 - 0.15 * d / config.T2_POINT_TOL_M, 3) * (0.8 if r.converted else 1)
                        return self._attach(e, r, "T2", s, f"same type, {d} m apart")
            if fam not in POINTLESS and in_extent and "T3" in self.tiers:
                for c, k in self._near(self._sorted_family.get(fam, []), ch, config.T3_POINT_TOL_M):
                    e = self.entities[k]
                    if e.section == r.section and self._can_join(e, r):
                        d = abs(c - ch)
                        return self._attach(e, r, "T3", round(0.75 - 0.15 * d / config.T3_POINT_TOL_M, 3),
                                            f"same family {fam} ({e.entity_type} vs {r.entity_type}), {d} m apart")
            rlabel = discriminating_label(r.label)
            if fam not in POINTLESS and in_extent and "T4" in self.tiers and rlabel:
                best = None
                for c, k in self._near(self._sorted_family.get(fam, []) if r.entity_type != "STRUCTURE_UNKNOWN"
                                       else [x for v in self._sorted_family.values() for x in v],
                                       ch, config.T4_WINDOW_M):
                    e = self.entities[k]
                    elabel = discriminating_label(e.label)
                    if not elabel or e.section != r.section or not self._can_join(e, r):
                        continue
                    sc = fuzz.token_set_ratio(rlabel, elabel)
                    if sc >= config.T4_MIN_SCORE and (best is None or sc > best[0]):
                        best = (sc, e, abs(c - ch))
                if best:
                    sc, e, d = best
                    return self._attach(e, r, "T4", round(0.5 * sc / 100, 3),
                                        f"label similarity {sc:.0f}, {d} m apart")
            e = self._new(r)
            return self._attach(e, r, "NEW", 1.0, "no match")

        # keyed (no chainage)
        if r.local_id:
            for k in self._by_type_id.get((r.entity_type, r.local_id.lower()), []):
                e = self.entities[k]
                if self._can_join(e, r):
                    return self._attach(e, r, "T1", 1.0, "same type and local id")
        e = self._new(r)
        return self._attach(e, r, "NEW", 1.0, "no match")


def resolve_all(records: list[SourceRecord], project: str = config.PROJECT_CODE,
                tiers: tuple[str, ...] = config.RESOLUTION_TIERS) -> tuple[dict[str, Entity], list[Resolution]]:
    rv = Resolver(project, tiers=tiers)
    # Deterministic: process in sheet/row order so identity never depends on dict ordering.
    res = [rv.resolve(r) for r in sorted(records, key=lambda r: (r.sheet or "", r.table_id, r.row_no, r.record_id))]
    return rv.entities, res
