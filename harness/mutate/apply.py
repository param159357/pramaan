"""Applying one mutation: to the source file (E2E) or to the stored assertions (logic-only).

E2E edits the document a consultant would have sent — a workbook cell, a word of PDF text — and
the whole pipeline runs again from that file. Logic-only writes the same change straight into the
assertions the checks read. A mutation the logic suite catches and the E2E suite misses is
extraction debt: the check works, the reader did not deliver the value to it.
"""
from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import pymupdf

from app.ingest.load import DESIGN_CH_ATTRS, EXISTING_ATTRS
from app.model.normalise import norm_value, parse_chainage

from harness.mutate.catalogue import Cell, Mutation, PdfText


# ---- E2E: edit the file ------------------------------------------------------

def mutate_file(m: Mutation, src: Path, dest: Path) -> Path:
    if isinstance(m.target, Cell):
        return _xlsx(src, dest, m.target.sheet, m.target.cell, m.new)
    return _pdf(src, dest, m.target, str(m.new))


def _sheet_part(z: zipfile.ZipFile, sheet: str) -> str:
    """The zip member that holds a sheet, via workbook.xml and its relationships."""
    wb = z.read("xl/workbook.xml").decode("utf-8")
    m = re.search(r'<sheet\b[^>]*\bname="' + re.escape(xml_escape(sheet, {'"': "&quot;"})) + r'"[^>]*?\br:id="([^"]+)"', wb)
    if not m:
        raise LookupError(f"no sheet {sheet!r}")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    t = re.search(r'<Relationship\b[^>]*\bId="' + re.escape(m.group(1)) + r'"[^>]*?\bTarget="([^"]+)"', rels) or \
        re.search(r'<Relationship\b[^>]*\bTarget="([^"]+)"[^>]*?\bId="' + re.escape(m.group(1)) + r'"', rels)
    target = t.group(1).lstrip("/")
    return target if target.startswith("xl/") else "xl/" + target


def _xlsx(src: Path, dest: Path, sheet: str, cell: str, value) -> Path:
    """Rewrite one cell in the sheet XML and copy every other byte of the workbook unchanged.

    Re-saving through openpyxl rewrites every float at lower precision (1252034.4999999986 becomes
    1252034.499999999) and drops formulas' cached values, so the null control caught it moving
    observations nobody mutated. The cell becomes a literal: its formula, if any, is removed.
    """
    with zipfile.ZipFile(src) as zin:
        part = _sheet_part(zin, sheet) if value is not None else None
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename == part:
                    xml = data.decode("utf-8")
                    rx = re.compile(r'<c\b(?=[^>]*\br="' + cell + r'")([^>]*?)(?:/>|>.*?</c>)', re.S)
                    m = rx.search(xml)
                    if not m:
                        raise LookupError(f"{sheet}!{cell} not in {part}")
                    attrs = re.sub(r'\s+t="[^"]*"', "", m.group(1))
                    if isinstance(value, str):
                        new = f'<c{attrs} t="inlineStr"><is><t>{xml_escape(value)}</t></is></c>'
                    else:
                        new = f"<c{attrs}><v>{value!r}</v></c>"
                    data = (xml[:m.start()] + new + xml[m.end():]).encode("utf-8")
                zout.writestr(info, data)
    return dest


def find_span(path: Path, t: PdfText) -> tuple[int, pymupdf.Rect, float]:
    """(page index, bbox, font size) of the nth span whose text is exactly t.text on t.page (1-based)."""
    with pymupdf.open(path) as doc:
        page = doc[t.page - 1]
        hits = []
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                if tuple(round(x, 1) for x in line["dir"]) != (1.0, 0.0):
                    continue
                for s in line["spans"]:
                    if s["text"].strip() == t.text:
                        hits.append((pymupdf.Rect(s["bbox"]), s["size"]))
        hits.sort(key=lambda h: (round(h[0].y0), h[0].x0))
        if len(hits) <= t.nth:
            raise LookupError(f"{path.name} p{t.page}: no occurrence {t.nth} of {t.text!r}")
        r, size = hits[t.nth]
        return t.page - 1, r, size


def _pdf(src: Path, dest: Path, t: PdfText, new: str) -> Path:
    pno, r, size = find_span(src, t)
    doc = pymupdf.open(src)
    try:
        page = doc[pno]
        # shrink the box so neighbouring characters survive the redaction; leave graphics untouched
        box = pymupdf.Rect(r.x0 + 0.3, r.y0 + 0.5, r.x1 - 0.3, r.y1 - 0.5)
        page.add_redact_annot(box)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=getattr(pymupdf, "PDF_REDACT_LINE_ART_NONE", 0))
        # baseline ≈ 80% of the span height below its top, as the original text sat
        page.insert_text((r.x0, r.y0 + 0.8 * (r.y1 - r.y0)), new, fontsize=size, fontname="tiro")
        doc.save(dest, garbage=0)
    finally:
        doc.close()
    return dest


def copy_file(src: Path, dest: Path) -> Path:
    shutil.copy2(src, dest)
    return dest


# ---- logic-only: edit the assertions -----------------------------------------------

def _norm(attribute: str, value) -> str | None:
    if attribute in DESIGN_CH_ATTRS or attribute in EXISTING_ATTRS:
        ch = parse_chainage(value)
        return None if ch is None else str(ch)
    return norm_value(value)


def inject(con, case_id: str, m: Mutation, doc_id: str, src: Path) -> int:
    """Rewrite the assertions that carry the target value. Returns how many were changed."""
    if isinstance(m.target, Cell):
        rows = con.execute("SELECT assertion_id, attribute, value_raw FROM assertions WHERE case_id=? AND doc_id=?"
                           " AND sheet=? AND cell=?", (case_id, doc_id, m.target.sheet, m.target.cell)).fetchall()
        # context assertions (block label, group) sit on the same cell but do not carry its value
        with_value = [r for r in rows if r["value_raw"] is not None
                      and r["attribute"] not in ("block", "length_basis", "group")]
    else:
        pno, r, _ = find_span(src, m.target)
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        with_value = []
        for a in con.execute("SELECT assertion_id, attribute, value_raw, bbox FROM assertions WHERE case_id=? AND"
                             " doc_id=? AND page_no=? AND bbox IS NOT NULL", (case_id, doc_id, pno + 1)):
            x0, y0, x1, y1 = json.loads(a["bbox"])
            if x0 - 0.5 <= cx <= x1 + 0.5 and y0 - 0.5 <= cy <= y1 + 0.5 and m.target.text in (a["value_raw"] or ""):
                with_value.append(a)
    n = 0
    for a in with_value:
        raw = str(m.new) if isinstance(m.target, Cell) else (a["value_raw"] or "").replace(m.target.text, str(m.new), 1)
        con.execute("UPDATE assertions SET value_raw=?, value_norm=? WHERE assertion_id=?",
                    (raw, _norm(a["attribute"], m.new if isinstance(m.target, Cell) else raw), a["assertion_id"]))
        n += 1
    con.commit()
    return n
