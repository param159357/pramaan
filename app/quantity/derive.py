"""The quantity engine: a measurement sheet re-derived against the issued TCS Schedule.

Exact arithmetic only — no geometric assumption. Every carriageway quantity in Mes-MCW(RE) is
Nos × Length × Width (× Depth) per TCS code. Substitute the issued schedule's length for the
sheet's length, hold everything else fixed, and the difference is the quantity the sheet does
not measure against the issued schedule. Price it at the RA rate of the item.

Blocks are compared in two ways:
  direct  the block's lengths are carriageway lengths (at least one equals the issued length)
  share   the block's lengths are a constant share of the sheet's own length table
          (earthen drain: 0.45 × and 0.55 × the net length), so the issued length is scaled
          by the same share before comparing
Anything else is listed as not compared, with the reason.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.model.normalise import norm_tcs
from app.quantity import exposure as X
from app.quantity.rates import Rate, norm_ref, ra_rates
from app.validate.data import doc_labels
from app.validate.intervals import sources

MES_SHEET = "Mes-MCW(RE)"
ABS_SHEET = "Abs-MCW(RE)"
LENGTH_TOL = 0.5          # metres; schedule lengths are whole metres, sheet lengths to 0.05 m
SHARE_TOL = 1e-6
SCHEDULE_ROLES = ("TCS_SCHEDULE", "SCHEDULE_B")


def _f(a: dict | None) -> float | None:
    if a is None:
        return None
    for v in (a.get("value_norm"), a.get("value_raw")):
        try:
            return float(v)
        except (TypeError, ValueError):
            continue
    return None


@dataclass
class MRow:
    row_no: int
    code: str
    attrs: dict[str, dict]

    def num(self, k: str) -> float | None:
        return _f(self.attrs.get(k))

    @property
    def unit(self) -> str | None:
        q = self.attrs.get("quantity")
        return q.get("unit") if q else None

    def recomputed(self, length: float | None = None) -> float | None:
        L = self.num("length_m") if length is None else length
        w = self.num("width_m")
        if L is None or w is None:
            return None
        nos = self.num("nos")
        d = self.num("depth_m")
        return (1.0 if nos is None else nos) * L * w * (1.0 if d is None else d)


@dataclass
class Block:
    item: int
    index: int
    label: str | None
    basis: str | None                 # 'Total Length' | 'Net Length' | 'Total' as printed
    rows: list[MRow] = field(default_factory=list)
    length_sum: dict | None = None    # the printed length-sum assertion

    @property
    def lengths(self) -> dict[str, float]:
        return {r.code: r.num("length_m") for r in self.rows if r.num("length_m") is not None}


@dataclass
class Item:
    no: int
    description: str | None
    attrs: dict[str, dict]
    blocks: list[Block] = field(default_factory=list)
    inputs: list[dict[str, dict]] = field(default_factory=list)


@dataclass
class AbsItem:
    no: int
    attrs: dict[str, dict]

    def num(self, k: str) -> float | None:
        return _f(self.attrs.get(k))

    @property
    def reference(self) -> str | None:
        return norm_ref((self.attrs.get("reference") or {}).get("value_norm"))

    @property
    def unit(self) -> str | None:
        return (self.attrs.get("unit") or {}).get("value_raw")


@dataclass
class Schedule:
    label: str
    doc_id: str
    lengths: dict[str, float]         # code → Σ segment length
    segments: dict[str, int]
    evidence: dict[str, list[dict]]   # code → evidence of its first segments

    @property
    def total(self) -> float:
        return sum(self.lengths.values())


# ---- reading --------------------------------------------------------------

def _grouped(con, case_id: str, sheet: str, types: tuple[str, ...]) -> dict[str, dict[str, dict]]:
    labels = doc_labels(con, case_id)
    q = ",".join("?" * len(types))
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    meta: dict[str, tuple] = {}
    for a in con.execute(f"SELECT * FROM assertions WHERE case_id=? AND sheet=? AND entity_type IN ({q})"
                         " ORDER BY row_no", (case_id, sheet, *types)):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        out[a["record_id"]][a["attribute"]] = a
        meta[a["record_id"]] = (a["entity_type"], a["row_no"])
    for rid, attrs in out.items():
        attrs["_type"], attrs["_row"] = {"value_raw": meta[rid][0]}, {"value_raw": meta[rid][1]}
    return out


def load_measurement(con, case_id: str, sheet: str = MES_SHEET) -> list[Item]:
    recs = _grouped(con, case_id, sheet, ("MEASURE_ITEM", "MEASURE_ROW", "MEASURE_LENGTH_SUM", "MEASURE_INPUT"))
    items: dict[int, Item] = {}
    rest = []
    for attrs in recs.values():
        t = attrs["_type"]["value_raw"]
        no = _f(attrs.get("boq_item"))
        if no is None:
            continue
        if t == "MEASURE_ITEM":
            items[int(no)] = Item(int(no), (attrs.get("description") or {}).get("value_raw"), attrs)
        else:
            rest.append((t, int(no), attrs))
    for t, no, attrs in sorted(rest, key=lambda x: x[2]["_row"]["value_raw"]):
        it = items.get(no)
        if it is None:
            continue
        if t == "MEASURE_INPUT":
            it.inputs.append(attrs)
            continue
        bi = _f(attrs.get("block"))
        if bi is None:                  # a row whose block label was not read belongs to no block
            continue
        bi = int(bi)
        blk = next((b for b in it.blocks if b.index == bi), None)
        if blk is None:
            blk = Block(no, bi, attrs["block"].get("value_raw"),
                        (attrs.get("length_basis") or {}).get("value_raw"))
            it.blocks.append(blk)
        if t == "MEASURE_ROW":
            code = norm_tcs((attrs.get("tcs_code") or {}).get("value_norm"))
            if code:
                blk.rows.append(MRow(attrs["_row"]["value_raw"], code, attrs))
        else:
            blk.length_sum = attrs.get("length_m")
    for it in items.values():
        it.blocks.sort(key=lambda b: b.index)
    return [items[k] for k in sorted(items)]


def load_abstract(con, case_id: str, sheet: str = ABS_SHEET) -> dict[int, AbsItem]:
    out = {}
    for attrs in _grouped(con, case_id, sheet, ("BOQ_ITEM",)).values():
        no = _f(attrs.get("boq_item"))
        if no is not None:
            out[int(no)] = AbsItem(int(no), attrs)
    return out


def issued_schedule(con, case_id: str) -> Schedule | None:
    """Per-code lengths of the issued TCS Schedule (Schedule B if the TCS Schedule is absent)."""
    roles = {r["doc_id"]: r["role"] for r in con.execute("SELECT doc_id, role FROM documents WHERE case_id=?",
                                                         (case_id,))}
    srcs = sources(con, case_id)
    for role in SCHEDULE_ROLES:
        for s in srcs:
            if roles.get(s.table.doc_id) != role or any(not g.code or not g.code.startswith("TCS-") for g in s.segs):
                continue
            lengths: dict[str, float] = defaultdict(float)
            segs: dict[str, int] = defaultdict(int)
            evid: dict[str, list[dict]] = defaultdict(list)
            for g in s.segs:
                lengths[g.code] += g.t - g.f
                segs[g.code] += 1
                if len(evid[g.code]) < 3:
                    evid[g.code] += g.ev
            return Schedule(s.label, s.table.doc_id, dict(lengths), dict(segs), dict(evid))
    return None


# ---- comparing ------------------------------------------------------------

@dataclass
class CodeCmp:
    code: str
    stated: float
    issued: float          # issued length, scaled by the block's share
    row: MRow

    @property
    def diff(self) -> float:
        return self.stated - self.issued

    @property
    def exact(self) -> bool:
        return abs(self.diff) <= LENGTH_TOL


@dataclass
class BlockCmp:
    block: Block
    kind: str                         # 'direct' | 'share' | 'not_compared'
    share: float = 1.0
    codes: list[CodeCmp] = field(default_factory=list)
    reason: str | None = None
    missing: list[str] = field(default_factory=list)    # issued codes the block does not measure

    @property
    def stated_total(self) -> float:
        return sum(c.stated for c in self.codes)

    @property
    def issued_total(self) -> float:
        return sum(c.issued for c in self.codes)

    @property
    def differing(self) -> list[CodeCmp]:
        return [c for c in self.codes if not c.exact]

    @property
    def covers_schedule(self) -> bool:
        return self.kind == "direct" and not self.missing


def compare_blocks(items: list[Item], sched: Schedule) -> list[BlockCmp]:
    out: list[BlockCmp] = []
    pending: list[Block] = []
    for it in items:
        for b in it.blocks:
            L = b.lengths
            known = {c: v for c, v in L.items() if c in sched.lengths}
            if any(abs(v - sched.lengths[c]) <= LENGTH_TOL for c, v in known.items()):
                cmp = BlockCmp(b, "direct", 1.0,
                               [CodeCmp(r.code, r.num("length_m"), sched.lengths[r.code], r)
                                for r in b.rows if r.code in sched.lengths and r.num("length_m") is not None])
                cmp.missing = sorted(set(sched.lengths) - set(L))
                out.append(cmp)
            else:
                pending.append(b)
    # the sheet's own length per code: the length most blocks use
    ref: dict[str, float] = {}
    votes: dict[str, Counter] = defaultdict(Counter)
    for c in out:
        for cc in c.codes:
            votes[cc.code][cc.stated] += 1
    for code, cnt in votes.items():
        ref[code] = cnt.most_common(1)[0][0]
    for b in pending:
        L = {c: v for c, v in b.lengths.items() if c in ref and ref[c]}
        ratios = {c: v / ref[c] for c, v in L.items()}
        vals = list(ratios.values())
        if len(vals) >= 2 and max(vals) - min(vals) <= SHARE_TOL * max(1.0, max(vals)):
            r = round(sum(vals) / len(vals), 6)
            out.append(BlockCmp(b, "share", r, [CodeCmp(row.code, row.num("length_m"), r * sched.lengths[row.code], row)
                                                for row in b.rows if row.code in L]))
        else:
            sample = next(iter(b.lengths.items()), None)
            out.append(BlockCmp(b, "not_compared", reason=(
                "no length equals a schedule length and the lengths are not a constant share of the sheet's own "
                "length table" + (f" (e.g. {sample[0]} {sample[1]:,.2f} m)" if sample else ""))))
    out.sort(key=lambda c: (c.block.item, c.block.index))
    return out


# ---- pricing ----------------------------------------------------------------

@dataclass
class ItemVariance:
    item: Item
    abs_item: AbsItem | None
    rate: Rate | None
    delta_row_unit: float             # Σ nos × (issued − stated) × width × depth, in the rows' unit
    row_unit: str | None
    delta: float | None               # converted to the abstract's unit
    unit: str | None
    rupees: float | None
    note: str | None = None
    blocks: list[BlockCmp] = field(default_factory=list)


def price_items(items: list[Item], cmps: list[BlockCmp], abstract: dict[int, AbsItem],
                rates: dict[str, Rate]) -> list[ItemVariance]:
    by_item: dict[int, list[BlockCmp]] = defaultdict(list)
    for c in cmps:
        if c.kind != "not_compared":
            by_item[c.block.item].append(c)
    out = []
    for it in items:
        cs = by_item.get(it.no)
        if not cs:
            continue
        dq, units = 0.0, set()
        for c in cs:
            for cc in c.codes:
                full = cc.row.recomputed(cc.issued)
                now = cc.row.recomputed()
                if full is None or now is None:
                    continue
                dq += full - now
                # earthen-drain rows print no unit: they are in the unit of the item they total into
                units.add(cc.row.unit or (it.attrs.get("total") or {}).get("unit"))
        ab = abstract.get(it.no)
        row_unit = next(iter(units)) if len(units) == 1 else None
        v = ItemVariance(it, ab, None, dq, row_unit, None, ab.unit if ab else None, None, blocks=cs)
        if ab is None:
            v.note = "no abstract item with this number"
        elif row_unit is None:
            v.note = "rows carry more than one unit"
        else:
            f = X.factor(row_unit, ab.unit)
            if f is None:
                v.note = f"no conversion from {row_unit} to {ab.unit}"
            else:
                v.delta = dq * f
                v.rate = rates.get(ab.reference or "")
                if v.rate is None:
                    v.note = f"reference {ab.reference} not in RA — not priced"
                else:
                    v.rupees = v.delta * v.rate.rate
        out.append(v)
    return out


# ---- the whole analysis -------------------------------------------------------

@dataclass
class QuantityResult:
    schedule: Schedule
    items: list[Item]
    abstract: dict[int, AbsItem]
    rates: dict[str, Rate]
    blocks: list[BlockCmp]
    variances: list[ItemVariance]

    @property
    def table(self) -> BlockCmp | None:
        """The sheet's TCS length table: the first block that measures every issued code."""
        return next((c for c in self.blocks if c.covers_schedule), None)

    @property
    def priced_total(self) -> float:
        return sum(v.rupees for v in self.variances if v.rupees)

    def lengths_by_code(self) -> dict[str, dict[float, list[int]]]:
        """code → {length used: [BOQ items]} across every directly compared block."""
        out: dict[str, dict[float, list[int]]] = defaultdict(lambda: defaultdict(list))
        for c in self.blocks:
            if c.kind != "direct":
                continue
            for cc in c.codes:
                if c.block.item not in out[cc.code][cc.stated]:
                    out[cc.code][cc.stated].append(c.block.item)
        return {k: dict(v) for k, v in out.items()}


def analyse(con, case_id: str) -> QuantityResult | None:
    items = load_measurement(con, case_id)
    sched = issued_schedule(con, case_id)
    if not items or sched is None:
        return None
    rates = ra_rates(con, case_id)
    abstract = load_abstract(con, case_id)
    cmps = compare_blocks(items, sched)
    return QuantityResult(sched, items, abstract, rates, cmps, price_items(items, cmps, abstract, rates))
