"""KMZ alignment reader: a zipped KML. Chainage markers come back as records with coordinates.

The NH-753B KMZ is an AutoCAD export: one folder of Point placemarks named by design chainage
('116+670' … '172+898', CAD block insertion points placed beside the centreline for legibility)
and folders of LineStrings (the drawn linework). Only the markers become assertions; the
linework is counted, not interpreted.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field

from app import config
from app.ingest.load import SourceRecord, _assertion
from app.ingest.workbook import Cell
from app.model.normalise import parse_chainage


@dataclass
class Marker:
    index: int            # placemark number within the KML, 1-based
    folder: str
    name: str
    chainage: int
    lon: float
    lat: float


@dataclass
class KmzResult:
    kml_name: str
    markers: list[Marker] = field(default_factory=list)
    unnamed_points: int = 0
    linestrings: int = 0


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def read_kmz(path: str) -> KmzResult:
    with zipfile.ZipFile(path) as z:
        kml = next(n for n in z.namelist() if n.lower().endswith(".kml"))
        root = ET.fromstring(z.read(kml))
    res = KmzResult(kml)
    n = 0

    def walk(el: ET.Element, folder: str) -> None:
        nonlocal n
        for child in el:
            tag = _local(child.tag)
            if tag in ("Folder", "Document"):
                name = next((c.text for c in child if _local(c.tag) == "name"), None) or folder
                walk(child, name.strip())
            elif tag == "Placemark":
                n += 1
                name = (next((c.text for c in child if _local(c.tag) == "name"), "") or "").strip()
                res.linestrings += sum(1 for e in child.iter() if _local(e.tag) == "LineString")
                pt = next((e for e in child.iter() if _local(e.tag) == "Point"), None)
                if pt is None:
                    continue
                coords = next((e.text for e in pt.iter() if _local(e.tag) == "coordinates"), "") or ""
                m = re.match(r"\s*([-\d.]+),([-\d.]+)", coords)
                ch = parse_chainage(name) if "+" in name else None
                if not m or ch is None:
                    res.unnamed_points += 1
                    continue
                res.markers.append(Marker(n, folder, name, ch, float(m.group(1)), float(m.group(2))))

    walk(root, "")
    res.markers.sort(key=lambda mk: mk.chainage)
    return res


def kmz_records(case_id: str, doc_id: str, res: KmzResult) -> list[SourceRecord]:
    """One ALIGNMENT_MARKER record per chainage marker. Provenance: folder as 'sheet',
    'Placemark <n>' as 'cell' — the KML has no pages."""
    tid = f"{doc_id}:KML"
    out = []
    for mk in res.markers:
        rec = SourceRecord(f"{tid}:pm{mk.index}", "row", tid, mk.folder, mk.index, "ALIGNMENT_MARKER", None,
                           config.DATUM_DESIGN, mk.chainage, mk.chainage, None, mk.name, extractor="kmz",
                           confidence=1.0)
        for attr, val, unit, norm in (("chainage", mk.name, "m", str(mk.chainage)),
                                      ("longitude", mk.lon, "deg", repr(mk.lon)),
                                      ("latitude", mk.lat, "deg", repr(mk.lat))):
            a = _assertion(case_id, doc_id, rec, attr, Cell(mk.index, 1, val), None,
                           config.DATUM_DESIGN if attr == "chainage" else None, value_norm=norm, unit=unit)
            a["cell"] = f"Placemark {mk.index}"
            rec.assertions.append(a)
        out.append(rec)
    return out
