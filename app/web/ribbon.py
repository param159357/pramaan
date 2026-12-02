"""The alignment ribbon: every chainage-indexed thing in the case on one strip of DESIGN chainage.

Lanes, top to bottom: each TCS segmentation source (intervals), structures, horizontal curves,
PVIs (points), the drawn FRL (a profile line), then the findings — one row per priority band, placed
at the chainages their evidence carries. Lane labels name each lane, so identity is never colour
alone; the findings rows carry priority by position as well as colour.
"""
from __future__ import annotations

import json
from collections import defaultdict
from html import escape

from app import config
from app.model.normalise import format_chainage
from app.validate.intervals import sources

W, LABEL_W, LANE_H, GAP = 1200, 190, 22, 8
STRUCT_FAMILIES = {"BRIDGE": "Bridges", "GRADE_SEPARATOR": "Grade separators", "CULVERT": "Culverts"}
PRIORITY_ROWS = ("CRITICAL", "MAJOR", "MINOR")


def finding_chainages(con, case_id: str) -> list[dict]:
    """Each finding with the design chainages its evidence carries (via the cited assertions)."""
    out = []
    for o in con.execute("SELECT obs_id, check_id, priority, title, evidence FROM observations WHERE case_id=?"
                         " AND status='finding'", (case_id,)):
        chs: set[int] = set()
        for e in json.loads(o["evidence"] or "[]"):
            if e.get("sheet") and e.get("cell"):
                rows = con.execute("SELECT ch_from_m, ch_to_m, datum FROM assertions WHERE case_id=? AND doc_id=?"
                                   " AND sheet=? AND cell=?", (case_id, e["doc_id"], e["sheet"], e["cell"]))
            elif e.get("page_no") and e.get("bbox"):
                rows = con.execute("SELECT ch_from_m, ch_to_m, datum FROM assertions WHERE case_id=? AND doc_id=?"
                                   " AND page_no=? AND bbox=?", (case_id, e["doc_id"], e["page_no"], e["bbox"]))
            else:
                continue
            for r in rows:
                if r["ch_from_m"] is not None and r["datum"] in (None, config.DATUM_DESIGN):
                    chs.add(int(r["ch_from_m"]))
        lo, hi = config.PROJECT_EXTENT_DESIGN
        chs = {c for c in chs if lo <= c <= hi}
        if chs:
            out.append(dict(obs_id=o["obs_id"], check_id=o["check_id"], priority=o["priority"], title=o["title"],
                            chainages=sorted(chs)))
    return out


def lanes(con, case_id: str) -> list[dict]:
    out: list[dict] = []
    for s in sources(con, case_id):
        out.append(dict(kind="interval", label=s.label, items=[
            dict(f=g.f, t=g.t, tip=f"{g.code or '—'} · {format_chainage(g.f)}–{format_chainage(g.t)} ({g.t - g.f:,} m)",
                 code=g.code) for g in s.segs]))
    fam_pts: dict[str, list] = defaultdict(list)
    for e in con.execute("SELECT family, entity_type, ch_from_m, label FROM entities WHERE case_id=? AND"
                         " ch_from_m IS NOT NULL AND datum='DESIGN' AND in_extent=1", (case_id,)):
        fam = e["family"]
        if fam in STRUCT_FAMILIES:
            fam_pts[STRUCT_FAMILIES[fam]].append(dict(ch=e["ch_from_m"], tip=f"{e['entity_type']} · "
                                                     f"{format_chainage(e['ch_from_m'])}" + (f" · {e['label']}" if e["label"] else "")))
        elif e["entity_type"] in ("HORIZONTAL_CURVE", "PVI", "HIP"):
            name = {"HORIZONTAL_CURVE": "Horizontal curves (PI)", "PVI": "PVIs", "HIP": "HIP blocks (drawings)"}
            fam_pts[name[e["entity_type"]]].append(dict(ch=e["ch_from_m"], tip=f"{name[e['entity_type']][:-1]} · "
                                                        f"{format_chainage(e['ch_from_m'])}"))
    for label in list(STRUCT_FAMILIES.values()) + ["Horizontal curves (PI)", "HIP blocks (drawings)", "PVIs"]:
        if fam_pts.get(label):
            out.append(dict(kind="point", label=f"{label} ({len(fam_pts[label])})", items=fam_pts[label]))
    frl = [(r["ch_from_m"], float(r["value_norm"])) for r in con.execute(
        "SELECT ch_from_m, value_norm FROM assertions WHERE case_id=? AND entity_type='PROFILE_STATION' AND"
        " attribute='frl_m' AND value_norm IS NOT NULL GROUP BY ch_from_m ORDER BY ch_from_m", (case_id,))]
    if frl:
        out.append(dict(kind="line", label="FRL on the drawings", items=frl))
    fs = finding_chainages(con, case_id)
    for p in PRIORITY_ROWS:
        rows = [f for f in fs if f["priority"] == p]
        if rows:
            out.append(dict(kind="finding", priority=p, label=f"Findings · {p.lower()} ({len(rows)})", items=rows))
    return out


def render(con, case_id: str) -> tuple[str, list[dict]]:
    ls = lanes(con, case_id)
    lo, hi = config.PROJECT_EXTENT_DESIGN
    x = lambda ch: LABEL_W + (ch - lo) / (hi - lo) * (W - LABEL_W - 10)
    parts, y = [], 24
    # km grid
    for km in range(lo // 1000 + 1, hi // 1000 + 1):
        if km % 5 == 0:
            parts.append(f'<line class="grid" x1="{x(km * 1000):.1f}" x2="{x(km * 1000):.1f}" y1="18" y2="__H__"/>'
                         f'<text class="tick" x="{x(km * 1000):.1f}" y="12" text-anchor="middle">{km}</text>')
    for ln in ls:
        h = 40 if ln["kind"] == "line" else LANE_H
        parts.append(f'<text class="lane-label" x="0" y="{y + h / 2 + 4:.1f}">{escape(ln["label"])}</text>')
        parts.append(f'<line class="lane-base" x1="{LABEL_W}" x2="{W - 10}" y1="{y + h:.1f}" y2="{y + h:.1f}"/>')
        if ln["kind"] == "interval":
            for i, s in enumerate(ln["items"]):
                x0, x1 = x(s["f"]) + 1, x(s["t"]) - 1          # 2px surface gap between segments
                parts.append(f'<rect class="seg s{i % 2}" x="{x0:.1f}" y="{y + 3}" width="{max(x1 - x0, 1):.1f}" '
                             f'height="{h - 6}" rx="2" data-tip="{escape(s["tip"])}"/>')
        elif ln["kind"] == "point":
            for p in ln["items"]:
                parts.append(f'<line class="pt" x1="{x(p["ch"]):.1f}" x2="{x(p["ch"]):.1f}" y1="{y + 4}" '
                             f'y2="{y + h - 4}"/><rect class="hit" x="{x(p["ch"]) - 3:.1f}" y="{y}" width="6" '
                             f'height="{h}" data-tip="{escape(p["tip"])}"/>')
        elif ln["kind"] == "line":
            zs = [z for _, z in ln["items"]]
            z0, z1 = min(zs), max(zs)
            pts = " ".join(f"{x(c):.1f},{y + h - 3 - (z - z0) / ((z1 - z0) or 1) * (h - 6):.1f}" for c, z in ln["items"])
            parts.append(f'<polyline class="frl" points="{pts}"/>'
                         f'<text class="tick" x="0" y="{y + h / 2 + 18:.1f}">{z0:.0f}–{z1:.0f} m</text>')
        else:
            for f in ln["items"]:
                for c in f["chainages"][:40]:
                    parts.append(f'<a href="/cases/{case_id}/findings/{f["obs_id"]}"><circle class="fd {ln["priority"].lower()}" '
                                 f'cx="{x(c):.1f}" cy="{y + h / 2:.1f}" r="4" data-tip="{escape(f["check_id"])} · '
                                 f'{format_chainage(c)} · {escape(f["title"][:140])}"/></a>')
        y += h + GAP
    svg = (f'<svg class="ribbon" viewBox="0 0 {W} {y + 4}" role="img" aria-label="Alignment ribbon, design chainage '
           f'{format_chainage(lo)} to {format_chainage(hi)}">' + "".join(parts).replace("__H__", str(y)) + "</svg>")
    return svg, ls


# ---------------------------------------------------------------- DEMO 2: the three TCS segmentations

TCS_ORDER = ("Schedule B", "TCS Schedule", "Cost Estimate")
TCS_NAMES = {"Schedule B": ("Schedule B", "contract schedule"),
             "TCS Schedule": ("TCS Schedule", "as issued"),
             "Cost Estimate": ("Cost estimate", "'TCS Schedule' sheet")}


def _tcs_sources(con, case_id: str):
    srcs = sources(con, case_id)
    key = lambda s: next((i for i, n in enumerate(TCS_ORDER) if s.label.startswith(n)), 9)
    return sorted(srcs, key=key)


def tcs_ribbon(con, case_id: str, lo: int | None = None, hi: int | None = None) -> dict:
    """Three lanes of TCS segments on DESIGN chainage, every boundary drawn as a tick through its lane.

    A boundary drawn in dark ink is printed at the same metre in at least one other source; a boundary in
    the highlight colour is printed nowhere else. Where a source has no segments the lane is hatched.
    """
    srcs = _tcs_sources(con, case_id)
    plo, phi = config.PROJECT_EXTENT_DESIGN
    lo, hi = max(lo or plo, plo), min(hi or phi, phi)
    if hi - lo < 200:
        lo, hi = plo, phi
    W, LW, TOP, LH, GAP = 1400, 200, 30, 54, 14
    x = lambda ch: LW + (ch - lo) / (hi - lo) * (W - LW - 12)
    bsets = [s.boundaries for s in srcs]
    parts = []
    step = next(s for s in (500, 1000, 2000, 5000, 10000) if (hi - lo) / s <= 14)
    y_end = TOP + len(srcs) * (LH + GAP)
    for ch in range((lo // step + 1) * step, hi + 1, step):
        parts.append(f'<line class="grid" x1="{x(ch):.1f}" x2="{x(ch):.1f}" y1="{TOP - 6}" y2="{y_end}"/>'
                     f'<text class="tick" x="{x(ch):.1f}" y="{TOP - 12}" text-anchor="middle">{format_chainage(ch)}</text>')
    codes = sorted({g.code or "—" for s in srcs for g in s.segs})
    shade = {c: ("#2f6fa8", "#7fa8cf", "#4c86bd", "#a9c4e0")[i % 4] for i, c in enumerate(codes)}
    stats = []
    for li, s in enumerate(srcs):
        y = TOP + li * (LH + GAP)
        others = set().union(*(b for j, b in enumerate(bsets) if j != li)) if len(bsets) > 1 else set()
        name, sub = next((v for k, v in TCS_NAMES.items() if s.label.startswith(k)), (s.label, ""))
        shared = len(bsets[li] & others)
        stats.append(dict(label=s.label, name=name, segments=len(s.segs), boundaries=len(bsets[li]), shared=shared,
                          first=s.segs[0].f, last=s.segs[-1].t,
                          coverage=sum(min(g.t, phi) - max(g.f, plo) for g in s.segs if g.t > plo and g.f < phi) / (phi - plo)))
        parts.append(f'<text class="lab" x="0" y="{y + LH / 2 - 3:.1f}">{escape(name)}</text>'
                     f'<text class="sub" x="0" y="{y + LH / 2 + 13:.1f}">{escape(sub)} · {len(s.segs)} segments</text>')
        # hatched where this source says nothing
        covered = [(g.f, g.t) for g in s.segs]
        holes, cur = [], lo
        for f, t in covered:
            if f > cur:
                holes.append((cur, min(f, hi)))
            cur = max(cur, t)
        if cur < hi:
            holes.append((cur, hi))
        for f, t in holes:
            if t > lo and f < hi and t - f > 0:
                f2, t2 = max(f, lo), min(t, hi)
                parts.append(f'<rect class="gap" x="{x(f2):.1f}" y="{y + 6}" width="{max(x(t2) - x(f2), 1):.1f}" height="{LH - 12}"/>')
                if x(t2) - x(f2) > 150:
                    parts.append(f'<text class="gapl" x="{(x(f2) + x(t2)) / 2:.1f}" y="{y + LH / 2 + 4:.1f}" '
                                 f'text-anchor="middle">not covered · {format_chainage(f2)} – {format_chainage(t2)}</text>')
        for g in s.segs:
            if g.t <= lo or g.f >= hi:
                continue
            f2, t2 = max(g.f, lo), min(g.t, hi)
            x0, x1 = x(f2), x(t2)
            e = g.ev[0] if g.ev else {}
            href = (f'/cases/{case_id}/evidence?doc_id={e.get("doc_id")}' +
                    (f'&sheet={e["sheet"]}&cell={e["cell"]}' if e.get("sheet") else
                     f'&page={e.get("page_no")}&bbox={e.get("bbox") or ""}&value={e.get("value") or ""}')) if e else "#"
            tip = f'{g.code or "—"} · {format_chainage(g.f)} – {format_chainage(g.t)} ({g.t - g.f:,} m) · {s.label}'
            parts.append(f'<a href="{escape(href)}"><rect class="seg" x="{x0:.1f}" y="{y + 10}" width="{max(x1 - x0, 0.8):.1f}" '
                         f'height="{LH - 20}" fill="{shade[g.code or "—"]}" data-tip="{escape(tip)}"/>')
            if x1 - x0 > 44:
                parts.append(f'<text x="{(x0 + x1) / 2:.1f}" y="{y + LH / 2 + 4:.1f}" text-anchor="middle" '
                             f'font-size="11" fill="#fff" pointer-events="none">{escape((g.code or "—").replace("TCS-", ""))}</text>')
            parts.append('</a>')
        for b in sorted(bsets[li]):
            if lo <= b <= hi:
                cls = "bd" if b in others else "bd alone"
                parts.append(f'<line class="{cls}" x1="{x(b):.1f}" x2="{x(b):.1f}" y1="{y + 3}" y2="{y + LH - 3}"/>')
    # where two adjacent lanes print the same boundary, join the ticks across the gap so agreement reads as one line
    for li in range(len(srcs) - 1):
        y0 = TOP + li * (LH + GAP) + LH - 3
        for b in sorted(bsets[li] & bsets[li + 1]):
            if lo <= b <= hi:
                parts.append(f'<line class="bd" x1="{x(b):.1f}" x2="{x(b):.1f}" y1="{y0}" y2="{y0 + GAP + 6}"/>')
    defs = ('<defs><pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            '<rect width="7" height="7" fill="#fafaf8"/><line x1="0" y1="0" x2="0" y2="7" stroke="#d6d6d2" stroke-width="2"/>'
            '</pattern></defs>')
    svg = (f'<svg class="tcs" viewBox="0 0 {W} {y_end + 4}" role="img" aria-label="TCS segmentation in three sources, '
           f'{format_chainage(lo)} to {format_chainage(hi)}">{defs}' + "".join(parts) + "</svg>")
    return dict(svg=svg, stats=stats, lo=lo, hi=hi)
