"""Suite A2: writing a mutation's new value into a copy of the file in a format that is harder to read.

Every op first makes the value change (the same one Suite B injects), then changes the format around it, and
returns what it did plus `verified`: None, or what went wrong. A failed verification is a harness error,
never a miss. The ops:

  text          rewrite the target span with (old, new) replacements; optional font (bold capitals)
  split2        the target span's new value printed over two lines
  join          the target span removed and its new value appended to another span of the same row
  direction     the target span re-set at 90° to its original direction
  move_rows     the rows between two anchors moved to a new page inserted after this one (optionally with
                the table header repeated); the value change is made first
  xl_cells      the target cell written as given text (or the new value), plus optional other cells
  xl_merge      the target cell set and merged with a neighbour, whose content is dropped
  xl_blank_row  the target cell set, then an empty row inserted above a given row (rows below renumbered)
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import pymupdf

from harness.mutate.apply import _sheet_part, _xlsx
from harness.mutate.apply30 import ROTATE_FOR_DIR, Span, _font, _spans, find, new_span_text
from harness.mutate.catalogue30 import Cell, M


def apply(m: M, src: Path, dest: Path) -> dict:
    op, prm = m.fmt
    if isinstance(m.target, Cell):
        return XL[op](m, prm, src, dest)
    doc = pymupdf.open(src)
    try:
        info = PDF[op](m, prm, doc)
        doc.save(dest, garbage=0)
    finally:
        doc.close()
    info["verified"] = _verify_pdf(dest, info)
    return info


# ---- PDF ------------------------------------------------------------------------------------------------

def _unrotated(page):
    class _Ctx:
        def __enter__(self):
            self.rot = page.rotation
            page.set_rotation(0)
            return page

        def __exit__(self, *a):
            page.set_rotation(self.rot)
    return _Ctx()


def _erase(page, spans: list[Span]) -> None:
    for s in spans:
        x0, y0, x1, y1 = s.bbox
        ax = s.dir[0] != 0
        page.add_redact_annot(pymupdf.Rect(x0 + (0.3 if ax else 0.5), y0 + (0.5 if ax else 0.3),
                                           x1 - (0.3 if ax else 0.5), y1 - (0.5 if ax else 0.3)))
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                          graphics=getattr(pymupdf, "PDF_REDACT_LINE_ART_NONE", 0))


def _put(page, origin, text: str, s: Span, rotate: int | None = None, font: str | None = None) -> None:
    page.insert_text(origin, text, fontsize=s.size, rotate=ROTATE_FOR_DIR[s.dir] if rotate is None else rotate,
                     **(dict(fontname=font) if font else _font(s.font)))


def _target(m: M, doc) -> tuple[Span, object]:
    s = find(doc, m.target)
    return s, doc[s.page_index]


def op_text(m: M, prm: dict, doc) -> dict:
    s, page = _target(m, doc)
    text = s.text
    for a, b in prm["replace"]:
        if a not in text:
            raise LookupError(f"{a!r} not in span {s.text!r}")
        text = text.replace(a, b, 1)
    with _unrotated(page):
        _erase(page, [s])
        _put(page, s.origin, text, s, font=prm.get("font"))
    return dict(page=s.page_index + 1, old_span=s.text, expect=[(s.page_index, text.strip())], gone=[(s.page_index, s.text.strip(), s.origin)])


def op_split2(m: M, prm: dict, doc) -> dict:
    s, page = _target(m, doc)
    first = s.text.replace(m.target.old, prm["first"], 1)
    with _unrotated(page):
        _erase(page, [s])
        _put(page, s.origin, first, s)
        _put(page, (s.origin[0], s.origin[1] + s.size), prm["second"], s)
    return dict(page=s.page_index + 1, old_span=s.text,
                expect=[(s.page_index, first.strip()), (s.page_index, prm["second"])], gone=[(s.page_index, s.text.strip(), s.origin)])


def op_join(m: M, prm: dict, doc) -> dict:
    s, page = _target(m, doc)
    with _unrotated(page):
        row = [x for x in _spans(page) if abs(x.center[1] - s.center[1]) < 3 and prm["into"] in x.text]
        if len(row) != 1:
            raise LookupError(f"p{s.page_index + 1}: {len(row)} spans with {prm['into']!r} on the target's row")
        into = row[0]
        joined = into.text.rstrip() + " " + s.text.strip().replace(str(m.old), str(m.new), 1)
        _erase(page, [s, into])
        _put(page, into.origin, joined, into)
    return dict(page=s.page_index + 1, old_span=s.text, expect=[(s.page_index, joined.strip())],
                gone=[(s.page_index, s.text.strip(), s.origin)])


def op_direction(m: M, prm: dict, doc) -> dict:
    s, page = _target(m, doc)
    text = new_span_text(m, s)
    turned = {(1, 0): (0, 1), (-1, 0): (0, -1), (0, 1): (1, 0), (0, -1): (-1, 0)}[s.dir]
    with _unrotated(page):
        _erase(page, [s])
        _put(page, s.origin, text, s, rotate=ROTATE_FOR_DIR[turned])
    return dict(page=s.page_index + 1, old_span=s.text, expect=[(s.page_index, text.strip(), turned)],
                gone=[(s.page_index, s.text.strip(), s.origin)])


def op_move_rows(m: M, prm: dict, doc) -> dict:
    s, page = _target(m, doc)
    pi = s.page_index
    text = new_span_text(m, s)
    with _unrotated(page):
        _erase(page, [s])
        _put(page, s.origin, text, s)
    with _unrotated(page):
        spans = [x for x in _spans(page) if x.text.strip()]
        f = [x for x in spans if x.text.strip() == prm["first"]]
        l = [x for x in spans if x.text.strip() == prm["last"]]
        if len(f) != 1 or len(l) != 1:
            raise LookupError(f"p{pi + 1}: row anchors {prm['first']!r}/{prm['last']!r} found {len(f)}/{len(l)} times")
        y0, y1 = f[0].bbox[1] - 3, l[0].bbox[3] + 3
        rows = [x for x in spans if y0 <= x.center[1] <= y1]
        head = []
        if prm.get("header"):
            h0 = min(x.bbox[1] for x in spans if x.text.strip().startswith(prm["header"][0])) - 1
            h1 = max(x.bbox[3] for x in spans if x.text.strip() == prm["header"][1] and x.center[1] < y0) + 1
            head = [x for x in spans if h0 <= x.center[1] <= h1]
        width, height = page.rect.width, page.rect.height
    new = doc.new_page(pi + 1, width=width, height=height)
    top = 80.0
    dy_h = top - (min(x.bbox[1] for x in head) if head else 0)
    hb = (max(x.bbox[3] for x in head) + dy_h + 8) if head else top
    dy_r = hb - y0
    for x in head:
        _put(new, (x.origin[0], x.origin[1] + dy_h), x.text, x)
    for x in rows:
        _put(new, (x.origin[0], x.origin[1] + dy_r), x.text, x)
    page = doc[pi]                      # inserting a page invalidates the old page object
    with _unrotated(page):
        _erase(page, rows)
    return dict(page=pi + 1, old_span=s.text, new_page=pi + 2, rows_moved=len({round(x.center[1]) for x in rows}),
                header_repeated=bool(head),
                expect=[(pi + 1, prm["first"]), (pi + 1, prm["last"]), (pi + 1, text.strip())],
                gone=[(pi, prm["first"]), (pi, prm["last"])])


def _verify_pdf(path: Path, info: dict) -> str | None:
    with pymupdf.open(path) as doc:
        cache = {}

        def texts(pi):
            if pi not in cache:
                page = doc[pi]
                page.set_rotation(0)
                cache[pi] = _spans(page)
            return cache[pi]
        for e in info["expect"]:
            pi, t = e[0], e[1]
            hits = [x for x in texts(pi) if x.text.strip() == t]
            if not hits:
                return f"p{pi + 1}: {t!r} not re-extracted as one span"
            if len(e) > 2 and not any(x.dir == tuple(e[2]) for x in hits):
                return f"p{pi + 1}: {t!r} not in direction {e[2]}"
        for g in info.get("gone", []):
            pi, t = g[0], g[1]
            if any(t == e[1] for e in info["expect"] if e[0] == pi):
                continue
            at = [x for x in texts(pi) if x.text.strip() == t
                  and (len(g) < 3 or abs(x.origin[0] - g[2][0]) + abs(x.origin[1] - g[2][1]) < 1.5)]
            if at:
                return f"p{pi + 1}: old span {t!r} still present"
    return None


PDF = dict(text=op_text, split2=op_split2, join=op_join, direction=op_direction, move_rows=op_move_rows)


# ---- workbooks ------------------------------------------------------------------------------------------

def _rewrite_part(src: Path, dest: Path, part: str, fn) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == part:
                data = fn(data.decode("utf-8")).encode("utf-8")
            zout.writestr(info, data)


def _part(src: Path, sheet: str) -> str:
    with zipfile.ZipFile(src) as z:
        return _sheet_part(z, sheet)


def _cell_xml(xml: str, ref: str) -> re.Match | None:
    return re.compile(r'<c\b(?=[^>]*\br="' + ref + r'")([^>]*?)(?:/>|>.*?</c>)', re.S).search(xml)


def _read_cells(path: Path, sheet: str, refs: list[str]) -> dict:
    with zipfile.ZipFile(path) as z:
        xml = z.read(_sheet_part(z, sheet)).decode("utf-8")
    out = {}
    for r in refs:
        mm = _cell_xml(xml, r)
        if not mm:
            out[r] = None
            continue
        body = mm.group(0)
        t = re.search(r"<t[^>]*>(.*?)</t>", body, re.S)
        v = re.search(r"<v>(.*?)</v>", body, re.S)
        out[r] = t.group(1) if t else (v.group(1) if v else "")
    return out, xml


def xl_cells(m: M, prm: dict, src: Path, dest: Path) -> dict:
    tmp = dest.with_suffix(".step.xlsx")
    value = prm.get("value", m.new)
    _xlsx(src, tmp, m.target.sheet, m.target.cell, value)
    cur = tmp
    for i, (ref, v) in enumerate(prm.get("cells", {}).items()):
        nxt = dest.with_suffix(f".step{i}.xlsx")
        _xlsx(cur, nxt, m.target.sheet, ref, v)
        cur.unlink()
        cur = nxt
    cur.replace(dest)
    want = {m.target.cell: str(value), **{k: str(v) for k, v in prm.get("cells", {}).items()}}
    got, _ = _read_cells(dest, m.target.sheet, list(want))
    bad = {k: (got[k], v) for k, v in want.items() if xml_escape(v) != got[k] and v != got[k]}
    return dict(cell=f"{m.target.sheet.strip()}!{m.target.cell}", written=want,
                verified=f"cells read back differently: {bad}" if bad else None)


def xl_merge(m: M, prm: dict, src: Path, dest: Path) -> dict:
    tmp = dest.with_suffix(".step.xlsx")
    _xlsx(src, tmp, m.target.sheet, m.target.cell, m.new)
    other, rng = prm["other"], f"{m.target.cell}:{prm['other']}"

    def fn(xml: str) -> str:
        mm = _cell_xml(xml, other)
        if mm:
            attrs = re.sub(r'\s+t="[^"]*"', "", mm.group(1))
            xml = xml[:mm.start()] + f"<c{attrs}/>" + xml[mm.end():]
        if "<mergeCells" in xml:
            xml = re.sub(r'<mergeCells count="(\d+)">', lambda g: f'<mergeCells count="{int(g.group(1)) + 1}">'
                         f'<mergeCell ref="{rng}"/>', xml, count=1)
        else:
            xml = xml.replace("</sheetData>", f'</sheetData><mergeCells count="1"><mergeCell ref="{rng}"/></mergeCells>', 1)
        return xml
    _rewrite_part(tmp, dest, _part(tmp, m.target.sheet), fn)
    tmp.unlink()
    got, xml = _read_cells(dest, m.target.sheet, [m.target.cell, other])
    ok = got[m.target.cell] == str(m.new) and not got[other] and f'<mergeCell ref="{rng}"/>' in xml
    return dict(cell=f"{m.target.sheet.strip()}!{rng}", merged=rng,
                verified=None if ok else f"merge not as written: {got}")


def xl_blank_row(m: M, prm: dict, src: Path, dest: Path) -> dict:
    tmp = dest.with_suffix(".step.xlsx")
    _xlsx(src, tmp, m.target.sheet, m.target.cell, m.new)
    k = int(prm["before"])
    col, row = re.fullmatch(r"([A-Z]+)(\d+)", m.target.cell).groups()
    moved_ref = f"{col}{int(row) + 1}" if int(row) >= k else m.target.cell

    def shift(n: str) -> str:
        return str(int(n) + 1) if int(n) >= k else n

    def fn(xml: str) -> str:
        if "<f" in xml or "<mergeCell " in xml:
            raise ValueError("blank-row op supports sheets without formulas or merges only")
        head, sep, rest = xml.partition("<sheetData>")
        data, sep2, tail = rest.partition("</sheetData>")
        data = re.sub(r'(<row\b[^>]*?\br=")(\d+)(")', lambda g: g.group(1) + shift(g.group(2)) + g.group(3), data)
        data = re.sub(r'(<c\b[^>]*?\br="[A-Z]+)(\d+)(")', lambda g: g.group(1) + shift(g.group(2)) + g.group(3), data)
        head = re.sub(r'(<dimension ref="[A-Z]+\d+:[A-Z]+)(\d+)(")', lambda g: g.group(1) + shift(g.group(2)) + g.group(3), head)
        return head + sep + data + sep2 + tail
    _rewrite_part(tmp, dest, _part(tmp, m.target.sheet), fn)
    tmp.unlink()
    above = f"{col}{k}"
    got, xml = _read_cells(dest, m.target.sheet, [moved_ref])
    blank = not re.search(r'<c\b[^>]*\br="[A-Z]+' + str(k) + r'"[^>]*>', xml)
    ok = got[moved_ref] == str(m.new) and blank
    return dict(cell=f"{m.target.sheet.strip()}!{m.target.cell}", now_at=moved_ref, blank_row=k,
                verified=None if ok else f"blank row {k}: {blank}; {moved_ref} reads {got[moved_ref]!r}"
                         + f" (row {above})")


XL = dict(xl_cells=xl_cells, xl_merge=xl_merge, xl_blank_row=xl_blank_row)
