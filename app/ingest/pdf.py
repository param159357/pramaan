"""PDF reader: page classification, dual-strategy table extraction, page text.

Strategy A — ruled tables (pdfplumber 'lines'). Grid indices are not trusted: merged header
cells in Schedule B sit one grid column away from their data. Logical columns are built
from the x-extent of the data cells, and each header fragment is attached by overlap.

Strategy B — text lines. Every row from strategy A is checked against the page's text
lines (its numeric tokens must appear, in order, on one line); unverified rows keep a lower
confidence. On a page where strategy A finds no table, rows of the chainage-interval shape
(`Sr From To Length …`) are recovered from the text directly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pdfplumber

from app.ingest import progress

from app.ingest.workbook import TOTAL_RE, Cell, Record, Table
from app.model.normalise import CH_TOKEN, CURRENCY_RE, NUM_GROUPED, NUM_GROUPED_RE, norm_text

NUM_RE = NUM_GROUPED_RE
CH_TOKEN_RE = re.compile(r"^" + CH_TOKEN + r"$")
INTERVAL_LINE_RE = re.compile(
    r"^\s*(\d{1,3})\s+(" + CH_TOKEN + r")\s+(" + CH_TOKEN + r")\s+(" + NUM_GROUPED + r")\s+(.+?)\s*$")
MAX_HEADER_ROWS = 6
MIN_SCANNED_CHARS = 50


@dataclass
class PageInfo:
    page_no: int
    kind: str              # 'digital' | 'scanned' | 'blank'
    n_chars: int
    n_images: int
    image_frac: float
    text: str


@dataclass
class PdfResult:
    pages: list[PageInfo] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)


def is_numeric_token(s: str) -> bool:
    s = s.strip()
    return bool(NUM_RE.match(s) or CH_TOKEN_RE.match(s))




def to_number(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    if v is None:
        return None
    # a currency marker in front ('Rs. 2,35,65,25,539' in DPR Table 10-1) is not part of the number
    s = CURRENCY_RE.sub("", str(v).strip()).replace(",", "")
    if NUM_RE.match(s):
        try:
            return float(s)
        except ValueError:
            return None
    return None


def classify_page(page) -> PageInfo:
    text = page.extract_text() or ""
    n = len(text.strip())
    area = float(page.width * page.height) or 1.0
    img_area = 0.0
    for im in page.images:
        w = max(0.0, float(im.get("x1", 0)) - float(im.get("x0", 0)))
        h = max(0.0, float(im.get("bottom", 0)) - float(im.get("top", 0)))
        img_area += w * h
    frac = min(1.0, img_area / area)
    if n >= MIN_SCANNED_CHARS:
        kind = "digital"
    elif frac > 0.5:
        kind = "scanned"
    else:
        kind = "blank"
    return PageInfo(page.page_number, kind, n, len(page.images), round(frac, 3), text)


# ---- strategy A ---------------------------------------------------------------

@dataclass
class _GCell:
    text: str
    bbox: tuple[float, float, float, float]


def _grid(table) -> list[list[_GCell]]:
    """Non-empty cells of a pdfplumber table, row by row, with their bboxes."""
    out = []
    texts = table.extract()
    for r_i, row in enumerate(table.rows):
        cells = []
        for c_i, bbox in enumerate(row.cells):
            if bbox is None:
                continue
            t = texts[r_i][c_i] if c_i < len(texts[r_i]) else None
            t = norm_text(t) if t else ""
            if t:
                cells.append(_GCell(t, tuple(float(x) for x in bbox)))
        out.append(cells)
    return out


TWO_CH_RE = re.compile(r"^(" + CH_TOKEN + r")\s+(" + CH_TOKEN + r")$")
TO_HEADER_RE = re.compile(r"(?i)(?:^|/ )To$")


def _split_from_to(rec: Record, headers: dict[int, str]) -> None:
    """A From cell holding two chainages, stacked over two lines of one cell, with its To cell empty: the second
    chainage is the To."""
    for j, name in headers.items():
        nxt = headers.get(j + 1)
        c = rec.cells.get(name)
        if c is None or nxt is None or nxt in rec.cells or not TO_HEADER_RE.search(nxt):
            continue
        m = TWO_CH_RE.match(str(c.value))
        if m:
            rec.cells[name] = Cell(c.row, c.col, m.group(1), c.page, c.bbox)
            rec.cells[nxt] = Cell(c.row, j + 1, m.group(2), c.page, c.bbox)


def _is_data_row(cells: list[_GCell]) -> bool:
    return len(cells) >= 2 and any(is_numeric_token(c.text) for c in cells)


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def _logical_columns(rows: list[list[_GCell]]) -> list[tuple[float, float]]:
    spans = sorted((c.bbox[0], c.bbox[2]) for row in rows for c in row)
    cols: list[list[float]] = []
    for x0, x1 in spans:
        for col in cols:
            ov = _overlap((x0, x1), (col[0], col[1]))
            if ov > 0.5 * min(x1 - x0, col[1] - col[0]):
                col[0], col[1] = min(col[0], x0), max(col[1], x1)
                break
        else:
            cols.append([x0, x1])
    # merging may have made earlier clusters overlap; one more pass
    cols.sort()
    merged: list[list[float]] = []
    for c in cols:
        if merged and _overlap((c[0], c[1]), (merged[-1][0], merged[-1][1])) > 0.5 * min(
                c[1] - c[0], merged[-1][1] - merged[-1][0]):
            merged[-1][1] = max(merged[-1][1], c[1])
        else:
            merged.append(list(c))
    return [(a, b) for a, b in merged]


def _col_of(bbox, cols) -> int | None:
    best, best_ov = None, 0.0
    for i, (a, b) in enumerate(cols):
        ov = _overlap((bbox[0], bbox[2]), (a, b))
        if ov > best_ov:
            best, best_ov = i, ov
    return best


def _header_paths(header_rows: list[list[_GCell]], cols) -> dict[int, str]:
    frags: dict[int, list[tuple[str, bool]]] = {i: [] for i in range(len(cols))}
    for row in header_rows:
        for c in row:
            hit = [i for i, (a, b) in enumerate(cols)
                   if _overlap((c.bbox[0], c.bbox[2]), (a, b)) > 0.3 * (b - a)]
            if not hit:
                j = _col_of(c.bbox, cols)
                hit = [j] if j is not None else []
            for i in hit:
                frags[i].append((c.text, len(hit) > 1))
    paths = {}
    for i, fr in frags.items():
        segs: list[list[str]] = [[]]
        for text, spans in fr:
            if spans and segs[-1]:
                segs.append([])
            segs[-1].append(text)
            if spans:
                segs.append([])
        name = " / ".join(" ".join(s) for s in segs if s)
        paths[i] = name or f"col{i + 1}"
    return paths


def _table_from_grid(doc_id: str, page_no: int, n: int, rows: list[list[_GCell]]) -> Table | None:
    h = 0
    while h < len(rows) and h < MAX_HEADER_ROWS and not _is_data_row(rows[h]):
        h += 1
    header_rows, data_rows = rows[:h], rows[h:]
    if not data_rows:
        return None
    cols = _logical_columns([r for r in data_rows if r])
    if len(cols) < 2:
        return None
    headers = _header_paths(header_rows, cols) if header_rows else {i: f"col{i + 1}" for i in range(len(cols))}
    t = Table(table_id=f"{doc_id}:p{page_no}:T{n}", sheet=None, header_rows=[page_no],
              headers={i + 1: headers[i] for i in range(len(cols))})
    t.has_header = bool(header_rows)  # type: ignore[attr-defined]
    _append_rows(t, data_rows, cols, page_no)
    return t


def _append_rows(t: Table, data_rows: list[list[_GCell]], cols, page_no: int) -> None:
    group = t.records[-1].group if t.records else None
    for row in data_rows:
        if not row:
            continue
        if len(row) == 1 and not is_numeric_token(row[0].text):
            group = row[0].text
            continue
        r_no = len(t.records) + 1
        rec = Record(row_no=r_no, kind="data", group=group, cells={})
        for c in row:
            j = _col_of(c.bbox, cols)
            if j is None:
                continue
            name = t.headers[j + 1]
            if name in rec.cells:  # two fragments in one logical column: join them
                old = rec.cells[name]
                rec.cells[name] = Cell(r_no, j + 1, f"{old.value} {c.text}", page_no,
                                       (min(old.bbox[0], c.bbox[0]), min(old.bbox[1], c.bbox[1]),
                                        max(old.bbox[2], c.bbox[2]), max(old.bbox[3], c.bbox[3])))
            else:
                rec.cells[name] = Cell(r_no, j + 1, c.text, page_no, c.bbox)
        _split_from_to(rec, t.headers)
        texts = [str(c.value) for c in rec.cells.values() if not is_numeric_token(str(c.value))]
        if any(TOTAL_RE.match(s) for s in texts):
            rec.kind = "total"
        t.records.append(rec)


def _verify(t: Table, page_lines: dict[int, list[str]]) -> None:
    """Strategy B cross-check: a row's numeric tokens must appear in order on one text line."""
    unverified = 0
    for rec in t.records:
        toks = [str(c.value).strip() for c in sorted(rec.cells.values(), key=lambda c: c.col)
                if is_numeric_token(str(c.value))]
        page = next(iter(rec.cells.values())).page if rec.cells else None
        if not toks or page is None:
            continue
        ok = any(_in_order(toks, line) for line in page_lines.get(page, []))
        rec.verified = ok  # type: ignore[attr-defined]
        if not ok:
            unverified += 1
    if unverified:
        t.notes.append(f"{unverified} of {len(t.records)} rows not confirmed by the page text")


def _in_order(tokens: list[str], line: str) -> bool:
    pos = 0
    for tok in tokens:
        i = line.find(tok, pos)
        if i < 0:
            return False
        pos = i + len(tok)
    return True


def _text_fallback(doc_id: str, page: PageInfo, n: int) -> Table | None:
    lines = [ln for ln in page.text.split("\n") if INTERVAL_LINE_RE.match(ln)]
    if len(lines) < 3:
        return None
    t = Table(table_id=f"{doc_id}:p{page.page_no}:X{n}", sheet=None, header_rows=[],
              headers={1: "Sr. No.", 2: "Chainage / From", 3: "Chainage / To", 4: "Length (m)", 5: "Text"})
    t.has_header = False  # type: ignore[attr-defined]
    for ln in lines:
        m = INTERVAL_LINE_RE.match(ln)
        r_no = len(t.records) + 1
        t.records.append(Record(r_no, "data", None, {
            t.headers[k]: Cell(r_no, k, m.group(k), page.page_no, None) for k in range(1, 6)}))
    t.notes.append("recovered from page text (no ruled table on this page)")
    return t


# ---- driver -------------------------------------------------------------------

def _same_header(a: Table, b: Table) -> bool:
    return list(a.headers.values()) == list(b.headers.values())


def read_pdf(path: Path | str, doc_id: str = "doc") -> PdfResult:
    res = PdfResult()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            info = classify_page(page)
            res.pages.append(info)
            progress.page(len(res.pages), len(pdf.pages))
            if info.kind != "digital":
                continue
            found = []
            for n, ft in enumerate(page.find_tables(), 1):
                rows = _grid(ft)
                if sum(1 for r in rows if r) < 2 or max((len(r) for r in rows), default=0) < 3:
                    continue  # a header fragment boxed on its own, not a table
                t = _table_from_grid(doc_id, page.page_number, n, rows)
                if t:
                    t.cols = _logical_columns([r for r in rows[len(rows) - len(t.records):] if r])  # type: ignore[attr-defined]
                    found.append(t)
            if not found:
                fb = _text_fallback(doc_id, info, 1)
                if fb:
                    found.append(fb)
            for t in found:
                prev = res.tables[-1] if res.tables else None
                if prev is not None and prev.records and _continues(prev, t):
                    _merge(prev, t)
                else:
                    res.tables.append(t)
    lines = {p.page_no: p.text.split("\n") for p in res.pages}
    for t in res.tables:
        _verify(t, lines)
        if not t.data_records:
            t.status = "quarantined"
            t.reasons.append("no data rows")
    return res


def _continues(prev: Table, t: Table) -> bool:
    prev_page = max(c.page for r in prev.records for c in r.cells.values())
    this_page = min(c.page for r in t.records for c in r.cells.values())
    if this_page != prev_page + 1:
        return False
    if getattr(t, "has_header", True):
        return _same_header(prev, t)
    return len(t.headers) == len(prev.headers)


def _merge(prev: Table, t: Table) -> None:
    names = list(prev.headers.values())
    for rec in t.records:
        r_no = len(prev.records) + 1
        cells = {}
        for c in rec.cells.values():
            name = names[c.col - 1]
            cells[name] = Cell(r_no, c.col, c.value, c.page, c.bbox)
        new = Record(r_no, rec.kind, rec.group, cells)
        if hasattr(rec, "verified"):
            new.verified = rec.verified  # type: ignore[attr-defined]
        prev.records.append(new)
    prev.header_rows.extend(p for p in t.header_rows if p not in prev.header_rows)
    prev.notes.extend(t.notes)
