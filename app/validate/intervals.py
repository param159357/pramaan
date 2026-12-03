"""Interval checks on chainage segmentations (TCS).

Per source (P-13, CHK-26): sorted, no gaps, no overlaps, Length = To − From, coverage.
Across sources (R-01): shared boundary points, identical intervals, TCS agreement on the
ground both cover. Only a cross-document model can see R-01: every source is internally clean.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app import config
from app.model.normalise import format_chainage, norm_tcs
from app.observe import priority as P
from app.observe.observation import FINDING, PASS, Observation, ev
from app.validate.data import TableData, tables

SAMPLE_STEP_M = 10


@dataclass
class Seg:
    f: int
    t: int
    code: str | None
    length: float | None
    row_no: int
    ev: list[dict] = field(default_factory=list)


@dataclass
class Source:
    table: TableData
    segs: list[Seg]

    @property
    def label(self) -> str:
        return self.table.label

    @property
    def boundaries(self) -> set[int]:
        return {s.f for s in self.segs} | {s.t for s in self.segs}

    def code_at(self, ch: float) -> str | None:
        for s in self.segs:
            if s.f <= ch < s.t:
                return s.code
        return None

    def seg_at(self, ch: float) -> Seg | None:
        for s in self.segs:
            if s.f <= ch < s.t:
                return s
        return None


def sources(con, case_id: str, entity_type: str = "TCS_SEGMENT") -> list[Source]:
    out = []
    for t in tables(con, case_id, {entity_type}):
        segs = []
        for r in t.rows:
            f, to = r.num("ch_from"), r.num("ch_to")
            if r.entity_type != entity_type or f is None or to is None:
                continue
            code = r.value("tcs_code")
            segs.append(Seg(int(f), int(to), norm_tcs(code) or code, r.num("length_m"), r.row_no,
                            [ev(r.attrs[k]) for k in ("ch_from", "ch_to", "tcs_code", "length_m") if k in r.attrs]))
        if segs:
            out.append(Source(t, sorted(segs, key=lambda s: (s.f, s.t))))
    return out


def _covered(segs: list[Seg], lo: int, hi: int) -> int:
    cov, cur = 0, lo
    for s in sorted(segs, key=lambda s: s.f):
        a, b = max(s.f, cur), min(s.t, hi)
        if b > a:
            cov += b - a
            cur = b
    return cov


def internal(src: Source) -> Observation:
    lo, hi = config.PROJECT_EXTENT_DESIGN
    gaps, overlaps, bad_len = [], [], []
    for a, b in zip(src.segs, src.segs[1:]):
        if b.f > a.t:
            gaps.append((a, b))
        elif b.f < a.t:
            overlaps.append((a, b))
    for s in src.segs:
        if s.length is not None and abs(s.length - (s.t - s.f)) > 0.5:
            bad_len.append(s)
    n_len = sum(1 for s in src.segs if s.length is not None)
    total = sum(s.length or 0 for s in src.segs)
    cov = _covered(src.segs, lo, hi)
    share = cov / (hi - lo)
    ok = not gaps and not overlaps and not bad_len
    rng = f"{format_chainage(src.segs[0].f)} → {format_chainage(src.segs[-1].t)}"
    len_txt = (f"Length = To − From on {n_len - len(bad_len)}/{n_len} rows" if n_len
               else "Length = To − From not checked (no Length column read)")
    summary = (f"{len(src.segs)} segments, {rng}: {len(gaps)} gaps, {len(overlaps)} overlaps, "
               f"{len_txt}" + (f", Σ length {total:,.0f} m" if n_len else "")
               + f", covering {share:.0%} of the design extent.")
    evid = []
    for a, b in (gaps + overlaps)[:10]:
        evid += a.ev[:2] + b.ev[:2]
    for s in bad_len[:10]:
        evid += s.ev
    return Observation(
        check_id="P-13", family="internal", status=PASS if ok else FINDING,
        title=(f"Interval contiguity and Length = To − From — {src.label}" if n_len
               else f"Interval contiguity (Length not read) — {src.label}"),
        summary=summary, impact=P.QUANTITY, base_priority=P.MINOR, method="exact",
        datum=config.DATUM_DESIGN, cites_chainage=True, key=src.table.table_id,
        detail=dict(segments=len(src.segs), range=rng, gaps=[(a.t, b.f) for a, b in gaps],
                    overlaps=[(b.f, a.t) for a, b in overlaps],
                    length_errors=[dict(row=s.row_no, frm=s.f, to=s.t, stated=s.length) for s in bad_len],
                    sum_length=total, coverage=round(share, 4)),
        evidence=evid or src.segs[0].ev + src.segs[-1].ev)


@dataclass
class PairResult:
    a: Source
    b: Source
    shared: int
    of: int
    identical: int
    code_diffs: list[tuple[Seg, Seg]]
    sample_agree: int
    sample_n: int

    @property
    def agrees(self) -> bool:
        return (self.identical == len(self.a.segs) == len(self.b.segs)) and not self.code_diffs


def compare(a: Source, b: Source) -> PairResult:
    ba, bb = a.boundaries, b.boundaries
    idx_b = {(s.f, s.t): s for s in b.segs}
    identical = [(s, idx_b[(s.f, s.t)]) for s in a.segs if (s.f, s.t) in idx_b]
    diffs = [(x, y) for x, y in identical if x.code != y.code]
    lo = max(a.segs[0].f, b.segs[0].f)
    hi = min(a.segs[-1].t, b.segs[-1].t)
    agree = n = 0
    ch = lo + SAMPLE_STEP_M / 2
    while ch < hi:
        ca, cb = a.code_at(ch), b.code_at(ch)
        if ca is not None and cb is not None:
            n += 1
            agree += ca == cb
        ch += SAMPLE_STEP_M
    return PairResult(a, b, len(ba & bb), max(len(ba), len(bb)), len(identical), diffs, agree, n)


def cross(srcs: list[Source]) -> list[Observation]:
    if len(srcs) < 2:
        return []
    lo, hi = config.PROJECT_EXTENT_DESIGN
    pairs = [compare(a, b) for i, a in enumerate(srcs) for b in srcs[i + 1:]]
    if all(p.agrees for p in pairs):
        return []  # the agreement itself is reported by the reconciliation sweep (P-07)
    # an outlier disagrees with every other source while those agree among themselves
    outliers = [s for s in srcs
                if all(not p.agrees for p in pairs if s in (p.a, p.b))
                and all(p.agrees for p in pairs if s not in (p.a, p.b))]
    others = [s for s in srcs if s not in outliers]
    src_rows = []
    for s in srcs:
        cov = _covered(s.segs, lo, hi)
        src_rows.append(dict(source=s.label, segments=len(s.segs),
                             range=f"{format_chainage(s.segs[0].f)} → {format_chainage(s.segs[-1].t)}",
                             coverage=f"{cov / (hi - lo):.0%}", covered_m=cov,
                             codes=len({x.code for x in s.segs if x.code})))
    pair_rows = [dict(a=p.a.label, b=p.b.label, shared_boundaries=f"{p.shared} of {p.of}",
                      identical_intervals=p.identical, tcs_differences_on_identical=len(p.code_diffs),
                      tcs_agreement_on_common_ground=(f"{p.sample_agree / p.sample_n:.0%}" if p.sample_n else "—"))
                 for p in pairs]
    worst = max(1 - min(_covered(s.segs, lo, hi) for s in srcs) / (hi - lo),
                max((1 - p.sample_agree / p.sample_n) if p.sample_n else 0 for p in pairs))
    if outliers and others:
        o = outliers[0]
        po = [p for p in pairs if o in (p.a, p.b)]
        shared = max(p.shared for p in po)
        of = max(p.of for p in po)
        cov = _covered(o.segs, lo, hi) / (hi - lo)
        agreeing = " and ".join(s.label for s in others)
        n_ident = min(len(s.segs) for s in others)
        title = (f"TCS segmentation: {o.label} shares {shared} of {of} boundary points with "
                 f"{agreeing}, and covers {cov:.0%} of the project")
        summary = (f"{agreeing} agree on {n_ident} of {n_ident} intervals with zero differences in the TCS "
                   f"assigned. {o.label} shares {shared} of {of} boundary points with them and covers "
                   f"{cov:.0%} of the design extent. Every source is internally clean; the disagreement "
                   f"exists only between documents. Which segmentation governs the quantities is a "
                   f"reconciliation request to the consultant.")
        sample = []
        evid = []
        for s in o.segs[:8]:
            row = dict(chainage=format_chainage(s.f), **{o.label: s.code})
            evid += s.ev[:1] + s.ev[2:3]
            for other in others:
                hit = other.seg_at(s.f + 0.5)
                row[other.label] = (f"{hit.code} ({format_chainage(hit.f)}–{format_chainage(hit.t)})"
                                    if hit else "—")
                if hit:
                    evid += hit.ev[2:3]
            sample.append(row)
    else:
        title = "TCS segmentation differs between sources"
        summary = "The segmentations do not agree; see the pair table."
        sample, evid = [], [e for s in srcs for e in s.segs[0].ev]
    return [Observation(
        check_id="R-01", family="reconciliation", status=FINDING, title=title, summary=summary,
        impact=P.QUANTITY, base_priority=P.MAJOR, magnitude={"share": round(worst, 3)}, method="exact",
        datum=config.DATUM_DESIGN, cites_chainage=True, key="tcs",
        detail=dict(sources=src_rows, pairs=pair_rows, sample=sample,
                    note="Cross-section governs carriageway, shoulder and drain widths and pavement "
                         "composition, so it drives pavement and earthwork quantity."),
        evidence=evid)]


def run(con, case_id: str) -> list[Observation]:
    srcs = sources(con, case_id)
    return [internal(s) for s in srcs] + cross(srcs)
