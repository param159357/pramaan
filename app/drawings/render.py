"""Page rendering for the evidence viewer.

A stored bbox is in the page's unrotated space (PyMuPDF / pdfplumber, origin top-left).
The rendered image is the page as displayed, rotation applied, so the highlight is mapped
through the page's rotation matrix and returned as fractions of the displayed page — the
browser positions it over the image at any size.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf

ZOOMS = (1.0, 2.0, 3.0)


def page_png(path: Path | str, page_no: int, zoom: float, cache_dir: Path) -> bytes:
    zoom = min(ZOOMS, key=lambda z: abs(z - zoom))
    key = hashlib.sha1(f"{Path(path).resolve()}|{Path(path).stat().st_mtime_ns}|{page_no}|{zoom}".encode()).hexdigest()
    out = cache_dir / f"{key}.png"
    if out.exists():
        return out.read_bytes()
    with pymupdf.open(str(path)) as doc:
        if not 1 <= page_no <= doc.page_count:
            raise IndexError(page_no)
        png = doc[page_no - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
    cache_dir.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png)
    return png


def page_geometry(path: Path | str, page_no: int, bbox: list[float] | None) -> dict:
    """Displayed page size (pt), page count, and the highlight as fractions of the displayed page."""
    with pymupdf.open(str(path)) as doc:
        if not 1 <= page_no <= doc.page_count:
            raise IndexError(page_no)
        page = doc[page_no - 1]
        w, h = page.rect.width, page.rect.height
        geo = dict(width=w, height=h, rotation=page.rotation, pages=doc.page_count, box=None)
        if bbox and len(bbox) == 4:
            r = pymupdf.Rect(bbox) * page.rotation_matrix
            r.normalize()
            geo["box"] = dict(left=r.x0 / w, top=r.y0 / h, width=max(r.width, 1) / w, height=max(r.height, 1) / h)
    return geo
