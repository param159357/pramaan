"""Small inline-SVG line charts, rendered on the server.

One y-axis per chart, recessive 1px solid grid, 2px lines with round joins, a legend for
two or more series, text in text ink (never the series colour). Hover is added by the page
(`profile.html`) from the same x values, so two charts sharing an x-axis share a crosshair.
"""
from __future__ import annotations

import math
from html import escape

W, PAD_L, PAD_R, PAD_T, PAD_B = 1000, 64, 120, 26, 36


def nice_ticks(lo: float, hi: float, n: int = 5) -> list[float]:
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw), default=10 * mag)
    start = math.ceil(lo / step) * step
    out, v = [], start
    while v <= hi + 1e-9:
        out.append(round(v, 10))
        v += step
    return out


def line_chart(chart_id: str, xs: list[float], series: list[dict], height: int = 300,
               y_label: str = "", x_label: str = "", y_fmt: str = "{:g}", x_fmt: str = "{:g}",
               refs: list[tuple[float, str]] | None = None, y_range: tuple[float, float] | None = None) -> str:
    """series: [{name, ys, color (CSS var), width}] drawn in order (first underneath)."""
    refs = refs or []
    ys_all = [y for s in series for y in s["ys"] if y is not None] + [r[0] for r in refs]
    ylo, yhi = y_range or (min(ys_all), max(ys_all))
    if not y_range:
        pad = (yhi - ylo) * 0.06 or 1
        ylo, yhi = ylo - pad, yhi + pad
    xlo, xhi = xs[0], xs[-1]
    ph = height - PAD_T - PAD_B
    pw = W - PAD_L - PAD_R

    def X(x):
        return PAD_L + (x - xlo) / (xhi - xlo) * pw

    def Y(y):
        return PAD_T + (yhi - y) / (yhi - ylo) * ph

    parts = [f'<svg id="{chart_id}" class="chart" viewBox="0 0 {W} {height}" role="img" '
             f'aria-label="{escape(y_label)} by {escape(x_label)}" data-x0="{PAD_L}" data-x1="{PAD_L + pw}" '
             f'data-top="{PAD_T}" data-bottom="{PAD_T + ph}">']
    for t in nice_ticks(ylo, yhi):
        parts.append(f'<line class="grid" x1="{PAD_L}" x2="{PAD_L + pw}" y1="{Y(t):.1f}" y2="{Y(t):.1f}"/>'
                     f'<text class="tick" x="{PAD_L - 8}" y="{Y(t) + 4:.1f}" text-anchor="end">{y_fmt.format(t)}</text>')
    for t in nice_ticks(xlo, xhi, 8):
        parts.append(f'<text class="tick" x="{X(t):.1f}" y="{PAD_T + ph + 18}" text-anchor="middle">{x_fmt.format(t)}</text>')
    parts.append(f'<line class="axis" x1="{PAD_L}" x2="{PAD_L + pw}" y1="{PAD_T + ph}" y2="{PAD_T + ph}"/>')
    if y_label:
        parts.append(f'<text class="axis-label" x="4" y="{PAD_T - 10}" text-anchor="start">{escape(y_label)}</text>')
    if x_label:
        parts.append(f'<text class="axis-label" x="{PAD_L + pw}" y="{height - 4}" text-anchor="end">{escape(x_label)}</text>')
    for y, label in refs:
        parts.append(f'<line class="ref" x1="{PAD_L}" x2="{PAD_L + pw}" y1="{Y(y):.1f}" y2="{Y(y):.1f}"/>'
                     f'<text class="ref-label" x="{PAD_L + pw + 6}" y="{Y(y) + 4:.1f}">{escape(label)}</text>')
    for s in series:
        pts, d = [], []
        for x, y in zip(xs, s["ys"]):
            if y is None:
                if pts:
                    d.append("M" + " L".join(pts))
                pts = []
                continue
            pts.append(f"{X(x):.1f},{Y(y):.2f}")
        if pts:
            d.append("M" + " L".join(pts))
        parts.append(f'<path class="series" d="{" ".join(d)}" stroke="var({s["color"]})" '
                     f'stroke-width="{s.get("width", 2)}"/>')
    # direct label at the line end (≤ 4 series), text ink with a colour key beside it
    if len(series) > 1:
        ends = []
        for s in series:
            last = next((y for y in reversed(s["ys"]) if y is not None), None)
            if last is not None:
                ends.append([Y(last), s])
        ends.sort(key=lambda t: t[0])
        for i in range(1, len(ends)):              # keep labels 14px apart
            ends[i][0] = max(ends[i][0], ends[i - 1][0] + 14)
        for y, s in ends:
            parts.append(f'<line x1="{PAD_L + pw + 6}" x2="{PAD_L + pw + 16}" y1="{y:.1f}" y2="{y:.1f}" '
                         f'stroke="var({s["color"]})" stroke-width="3" stroke-linecap="round"/>'
                         f'<text class="end-label" x="{PAD_L + pw + 20}" y="{y + 4:.1f}">{escape(s["short"])}</text>')
    parts.append(f'<line class="crosshair" x1="0" x2="0" y1="{PAD_T}" y2="{PAD_T + ph}" visibility="hidden"/>')
    parts.append(f'<rect class="hit" x="{PAD_L}" y="{PAD_T}" width="{pw}" height="{ph}"/>')
    parts.append("</svg>")
    return "".join(parts)
