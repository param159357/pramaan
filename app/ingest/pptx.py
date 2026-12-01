"""PowerPoint reader: slide tables (continuations merged) and slide text."""
from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.util import Emu

from app.ingest.pdf import PageInfo, PdfResult, is_numeric_token
from app.ingest.workbook import TOTAL_RE, Cell, Record, Table
from app.model.normalise import norm_text


def _pt(v) -> float:
    return round(Emu(int(v or 0)).pt, 1)


def read_pptx(path: Path | str, doc_id: str = "doc") -> PdfResult:
    prs = Presentation(str(path))
    res = PdfResult()
    for s_no, slide in enumerate(prs.slides, 1):
        texts = []
        n = 0
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                texts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                n += 1
                t = _table(doc_id, s_no, n, shape)
                if t is None:
                    continue
                prev = res.tables[-1] if res.tables else None
                if prev is not None and _continues(prev, t, s_no):
                    _merge(prev, t)
                else:
                    res.tables.append(t)
                texts.extend(" | ".join(c.text for c in row.cells) for row in shape.table.rows)
        text = "\n".join(texts)
        res.pages.append(PageInfo(s_no, "slide", len(text), 0, 0.0, text))
    return res


def _table(doc_id: str, s_no: int, n: int, shape) -> Table | None:
    grid = [[norm_text(c.text) for c in row.cells] for row in shape.table.rows]
    if len(grid) < 2 or len(grid[0]) < 2:
        return None
    header = grid[0]
    body = grid[1:]
    headers = {i + 1: (h or f"col{i + 1}") for i, h in enumerate(header)}
    t = Table(table_id=f"{doc_id}:s{s_no}:T{n}", sheet=None, header_rows=[s_no], headers=headers)
    bbox = (_pt(shape.left), _pt(shape.top), _pt(shape.left + shape.width), _pt(shape.top + shape.height))
    for row in body:
        if not any(row):
            continue
        r_no = len(t.records) + 1
        cells = {headers[i + 1]: Cell(r_no, i + 1, v, s_no, bbox) for i, v in enumerate(row) if v}
        texts = [v for v in row if v and not is_numeric_token(v)]
        kind = "total" if any(TOTAL_RE.match(s) for s in texts) else "data"
        t.records.append(Record(r_no, kind, None, cells))
    return t if t.records else None


def _continues(prev: Table, t: Table, s_no: int) -> bool:
    last = max(c.page for r in prev.records for c in r.cells.values())
    return s_no == last + 1 and list(prev.headers.values()) == list(t.headers.values())


def _merge(prev: Table, t: Table) -> None:
    for rec in t.records:
        r_no = len(prev.records) + 1
        cells = {k: Cell(r_no, c.col, c.value, c.page, c.bbox) for k, c in rec.cells.items()}
        prev.records.append(Record(r_no, rec.kind, rec.group, cells))
    prev.header_rows.extend(t.header_rows)
