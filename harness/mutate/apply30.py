"""Applying a catalogue30 mutation: to a copy of the source file (Suite A) or to the assertion layer (Suite B).

PDF text is rewritten span by span. The span holding the target text is redacted and re-set with the same
text, the value replaced, at the original baseline, size and direction (drawings are rotated 270° and their
HIP blocks run vertically on the unrotated page). Every rewrite is verified by re-extracting the page: the
new text must come back as one span, in the same direction, within 2 pt of where the old one was, and the
old span must be gone. A rewrite that fails verification is a harness error, never counted as a miss.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from harness.mutate.apply import _norm, _xlsx
from harness.mutate.catalogue30 import Cell, M, PdfSpan

ROTATE_FOR_DIR = {(1, 0): 0, (0, 1): 270, (-1, 0): 180, (0, -1): 90}


@dataclass
class Span:
    page_index: int
    text: str
    bbox: tuple
    origin: tuple
    size: float
    font: str
    dir: tuple

    @property
    def center(self) -> tuple:
        x0, y0, x1, y1 = self.bbox
        return (x0 + x1) / 2, (y0 + y1) / 2


def _spans(page) -> list[Span]:
    out = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            d = tuple(round(x) for x in line["dir"])
            if tuple(round(x, 2) for x in line["dir"]) != tuple(float(x) for x in d):
                continue                                   # slanted text: not rewritten
            for s in line["spans"]:
                out.append(Span(page.number, s["text"], tuple(s["bbox"]), tuple(s["origin"]), s["size"], s["font"], d))
    return out


def find(doc, t: PdfSpan) -> Span:
    """The span a PdfSpan target names, on the unrotated page."""
    pages = [t.page - 1] if t.page else range(len(doc))
    for pi in pages:
        page = doc[pi]
        rot = page.rotation
        page.set_rotation(0)
        try:
            spans = _spans(page)
        finally:
            page.set_rotation(rot)
        hit = (lambda s: s.text.strip() == t.old) if t.exact else (lambda s: t.old in s.text)
        if t.near:
            anchors = [s for s in spans if t.near in s.text]
            if not anchors:
                continue
            a = anchors[0]
            cands = [s for s in spans if hit(s)]
            if not cands:
                raise LookupError(f"p{pi + 1}: no span with {t.old!r}")
            # a table row first (same line as the anchor, across the reading direction), then the nearest
            across = (lambda s: abs(s.center[1] - a.center[1])) if a.dir[0] else (lambda s: abs(s.center[0] - a.center[0]))
            return min(cands, key=lambda s: (across(s) > 4, math.dist(s.center, a.center)))
        cands = [s for s in spans if hit(s)]
        if len(cands) > t.nth:
            return cands[t.nth]
        if t.page:
            raise LookupError(f"p{t.page}: no occurrence {t.nth} of {t.old!r}")
    raise LookupError(f"no page holds {t.near or t.old!r}")


def new_span_text(m: M, s: Span) -> str:
    """The span's own text with the mutated value written into the targeted occurrence."""
    t: PdfSpan = m.target
    at = s.text.index(t.old)                             # the target text inside the span
    seg = t.old.replace(str(m.old), str(m.new), 1)
    return s.text[:at] + seg + s.text[at + len(t.old):]


def _font(name: str) -> dict:
    """insert_text font arguments: a base-14 face (WinAnsi), Times for a serif original, Helvetica otherwise.

    An embedded TrueType face was tried: its subset maps the space and hyphen glyphs back to U+00A0 and U+00AD
    on extraction, so '84-2019' re-reads as '84­2019' — a harness artefact the reader would rightly fail on.
    The base-14 faces re-extract every ASCII character as itself; a span holding a character outside WinAnsi
    is not used as a target (verify_pdf would reject it).
    """
    n = name.lower()
    serif = "times" in n or ("serif" in n and "sans" not in n)
    bold = "bold" in n
    return dict(fontname=("tibo" if bold else "tiro") if serif else ("hebo" if bold else "helv"))


def mutate_pdf(m: M, src: Path, dest: Path) -> dict:
    doc = pymupdf.open(src)
    try:
        s = find(doc, m.target)
        text = new_span_text(m, s)
        page = doc[s.page_index]
        rot = page.rotation
        page.set_rotation(0)
        x0, y0, x1, y1 = s.bbox
        along_x = s.dir[0] != 0
        # shrink the box a little so the neighbouring span's glyphs survive; leave graphics untouched
        box = pymupdf.Rect(x0 + (0.3 if along_x else 0.5), y0 + (0.5 if along_x else 0.3),
                           x1 - (0.3 if along_x else 0.5), y1 - (0.5 if along_x else 0.3))
        page.add_redact_annot(box)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=getattr(pymupdf, "PDF_REDACT_LINE_ART_NONE", 0))
        page.insert_text(s.origin, text, fontsize=s.size, rotate=ROTATE_FOR_DIR[s.dir], **_font(s.font))
        page.set_rotation(rot)
        doc.save(dest, garbage=0)
    finally:
        doc.close()
    return dict(page=s.page_index + 1, old_span=s.text, new_span=text, bbox=[round(v, 1) for v in s.bbox],
                dir=list(s.dir), verified=verify_pdf(dest, s, text))


def verify_pdf(path: Path, old: Span, new_text: str) -> str | None:
    """None if the page re-extracts the new span where the old one was; otherwise what went wrong."""
    with pymupdf.open(path) as doc:
        page = doc[old.page_index]
        page.set_rotation(0)
        spans = _spans(page)
    near = [s for s in spans if math.dist(s.origin, old.origin) < 1.5 and s.dir == old.dir]
    if not any(s.text.strip() == new_text.strip() for s in near):
        got = [s.text for s in near]
        return f"new span {new_text!r} not re-extracted at p{old.page_index + 1} {old.bbox} (near: {got})"
    if old.text.strip() != new_text.strip() and any(s.text.strip() == old.text.strip() for s in near):
        return f"old span {old.text!r} still present"
    return None


def mutate_file(m: M, src: Path, dest: Path) -> dict:
    if m.fmt:
        from harness.mutate import format_ops
        return format_ops.apply(m, src, dest)
    if isinstance(m.target, Cell):
        _xlsx(src, dest, m.target.sheet, m.target.cell, m.new)
        return dict(cell=f"{m.target.sheet.strip()}!{m.target.cell}", verified=verify_xlsx(dest, m))
    return mutate_pdf(m, src, dest)


def verify_xlsx(path: Path, m: M) -> str | None:
    import warnings
    import openpyxl
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        v = wb[m.target.sheet][m.target.cell].value
        wb.close()
    if str(v) != str(m.new) and not (isinstance(v, (int, float)) and isinstance(m.new, (int, float))
                                     and math.isclose(v, m.new)):
        return f"{m.target.sheet}!{m.target.cell} reads {v!r}, expected {m.new!r}"
    return None


# ---- Suite B: the assertion layer ---------------------------------------------------------------------

def inject(con, case_id: str, m: M, doc_id: str, src: Path) -> dict:
    """Write the mutation into the stored assertions (and the stored page text for PDFs).

    Returns what was rewritten: {'assertions': n, 'page_text': n}. Nothing is re-derived: entities,
    records and every other table stay as the reader left them, exactly as the brief asks (the rule engine
    alone, reading the changed value).
    """
    if isinstance(m.target, Cell):
        rows = con.execute("SELECT assertion_id, attribute, value_raw FROM assertions WHERE case_id=? AND doc_id=?"
                           " AND sheet=? AND cell=?", (case_id, doc_id, m.target.sheet, m.target.cell)).fetchall()
        n = 0
        for a in rows:
            if a["value_raw"] is None or a["attribute"] in ("block", "length_basis", "group", "label"):
                continue
            con.execute("UPDATE assertions SET value_raw=?, value_norm=? WHERE assertion_id=?",
                        (str(m.new), _norm(a["attribute"], m.new), a["assertion_id"]))
            n += 1
        con.commit()
        return dict(assertions=n, page_text=0)
    with pymupdf.open(src) as doc:
        s = find(doc, m.target)       # assertion boxes are stored in the unrotated frame, as find() reads
    text = new_span_text(m, s)
    t: PdfSpan = m.target
    seg_old, seg_new = t.old, t.old.replace(str(m.old), str(m.new), 1)
    page_no = s.page_index + 1
    boxes = [pymupdf.Rect(s.bbox)]
    n = 0
    for a in con.execute("SELECT assertion_id, attribute, value_raw, bbox FROM assertions WHERE case_id=? AND"
                         " doc_id=? AND page_no=? AND bbox IS NOT NULL", (case_id, doc_id, page_no)).fetchall():
        try:
            ab = pymupdf.Rect(json.loads(a["bbox"]))
        except (ValueError, TypeError):
            continue
        raw = a["value_raw"] or ""
        if not any((ab & b).get_area() > 0 or ab.contains(b) for b in boxes):
            continue
        if seg_old in raw:
            new_raw = raw.replace(seg_old, seg_new, 1)
        elif str(m.old) in raw and len(raw) <= len(s.text) + 2:
            # a field the reader split out of the span ('5.0' from 'e(%) = 5.0', '80 km/h' from 'Design Speed …')
            new_raw = raw.replace(str(m.old), str(m.new), 1)
        else:
            continue
        con.execute("UPDATE assertions SET value_raw=?, value_norm=? WHERE assertion_id=?",
                    (new_raw, _norm(a["attribute"], new_raw), a["assertion_id"]))
        n += 1
    # the stored page text: the span's text, or failing that the target text, replaced once
    pt = 0
    row = con.execute("SELECT text FROM pages WHERE doc_id=? AND page_no=?", (doc_id, page_no)).fetchone()
    if row and row["text"] and m.text_edit:
        a, b = m.text_edit
        if row["text"].count(a) != 1:
            raise LookupError(f"page text p{page_no}: {a!r} occurs {row['text'].count(a)} times, expected once")
        con.execute("UPDATE pages SET text=? WHERE doc_id=? AND page_no=?", (row["text"].replace(a, b), doc_id, page_no))
        pt = 1
    elif row and row["text"]:
        body = row["text"]
        for old_s, new_s in ((s.text.strip(), text.strip()), (seg_old, seg_new)):
            if old_s and old_s in body:
                if body.count(old_s) > 1 and t.near:
                    # several identical spans on the page: take the one after the anchor text
                    k = body.find(t.near)
                    at = body.find(old_s, k if k >= 0 else 0)
                    if at < 0:
                        at = body.find(old_s)
                else:
                    at = body.find(old_s)
                body = body[:at] + new_s + body[at + len(old_s):]
                pt = 1
                break
        if pt:
            con.execute("UPDATE pages SET text=? WHERE doc_id=? AND page_no=?", (body, doc_id, page_no))
    con.commit()
    return dict(assertions=n, page_text=pt)
