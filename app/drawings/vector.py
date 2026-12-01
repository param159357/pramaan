"""Vector text harvest from CAD drawing sheets (build plan §5.2).

Every span comes back with its bbox and its writing direction. Direction matters: on the
A3 Plan & Profile sheets the band labels are rotated (0,1) while the data values are
horizontal (1,0). Grouping naively by y finds nothing.

Coordinates are PyMuPDF's unrotated page space (origin top-left), the same space
pdfplumber reports for unrotated pages. The evidence viewer applies the page rotation
when it draws a highlight, so stored bboxes never depend on how a sheet is displayed.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import pymupdf

from app.ingest.pdf import MIN_SCANNED_CHARS, PageInfo

Bbox = tuple[float, float, float, float]


@dataclass(frozen=True)
class Span:
    text: str
    bbox: Bbox
    dir: tuple[float, float]     # (1,0) horizontal, (0,1) rotated
    size: float

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2


def spans(page: pymupdf.Page) -> Iterator[Span]:
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            d = (round(line["dir"][0], 1) + 0.0, round(line["dir"][1], 1) + 0.0)  # +0.0: no -0.0
            for s in line["spans"]:
                t = s["text"].strip()
                if t:
                    yield Span(t, tuple(round(v, 2) for v in s["bbox"]), d, round(s["size"], 2))


def union(boxes: list[Bbox]) -> Bbox:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def classify_page(page: pymupdf.Page, text: str) -> PageInfo:
    """Same classes as the pdfplumber reader: digital / scanned / blank."""
    n = len(text.strip())
    area = float(page.rect.width * page.rect.height) or 1.0
    infos = page.get_image_info()
    img = sum(max(0.0, i["bbox"][2] - i["bbox"][0]) * max(0.0, i["bbox"][3] - i["bbox"][1]) for i in infos)
    frac = min(1.0, img / area)
    kind = "digital" if n >= MIN_SCANNED_CHARS else "scanned" if frac > 0.5 else "blank"
    return PageInfo(page.number + 1, kind, n, len(infos), round(frac, 3), text)


def open_doc(path: Path | str) -> pymupdf.Document:
    return pymupdf.open(str(path))
