"""Drawing sets → pages, source records and assertions.

One pass over the sheets: each page's spans are read once and given to the page
classifier, the HIP block reader and the profile band reader. Every reading becomes an
assertion carrying its page and bbox, repeats on overlapping sheets included — a station
printed on two sheets is one record with two pages of evidence, so a disagreement between
the sheets stays visible to the checks.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from app import config
from app.drawings import hip as hipmod
from app.drawings import profile_band as pb
from app.drawings.vector import Bbox, classify_page, open_doc, spans
from app.ingest import progress
from app.ingest.classify import classify_document
from app.ingest.load import SourceRecord
from app.ingest.pdf import PageInfo

DRAWING_ROLES = {"PLAN_PROFILE", "ROAD_FURNITURE", "TCS_DRAWINGS"}
EXTRACTOR = "pdf-vector"


def is_drawing(filename: str) -> bool:
    return classify_document(filename)[0] in DRAWING_ROLES


@dataclass
class DrawingTable:
    """A harvested set, summarised for the sheet_tables listing."""
    table_id: str
    name: str
    n_rows: int
    headers: dict
    pages: list[int]
    notes: list[str] = field(default_factory=list)


@dataclass
class DrawingResult:
    pages: list[PageInfo] = field(default_factory=list)
    hip_occurrences: list[hipmod.HipBlock] = field(default_factory=list)
    hips: list[hipmod.HipBlock] = field(default_factory=list)
    profile: pb.Harvest = field(default_factory=pb.Harvest)
    records: list[SourceRecord] = field(default_factory=list)
    tables: list[DrawingTable] = field(default_factory=list)


def _bbox(b: Bbox) -> str:
    return json.dumps([round(x, 1) for x in b])


def _assertion(case_id: str, doc_id: str, rec: SourceRecord, attribute: str, raw: str, norm: str | None,
               page_no: int, bbox: Bbox, unit: str | None) -> dict:
    return dict(case_id=case_id, entity_type=rec.entity_type, alignment=config.DEFAULT_ALIGNMENT,
                section=rec.section, datum=rec.datum, ch_from_m=rec.ch_from, ch_to_m=rec.ch_to,
                attribute=attribute, value_raw=raw, value_norm=norm, unit=unit, doc_id=doc_id,
                page_no=page_no, sheet=None, cell=None, table_id=rec.table_id, row_no=rec.row_no,
                bbox=_bbox(bbox), extractor=EXTRACTOR, confidence=1.0, record_id=rec.record_id)


HIP_UNITS = {"radius_m": "m", "lc_m": "m", "ls1_m": "m", "ls2_m": "m", "design_speed_kmph": "km/h",
             "superelevation_pct": "%", "deflection": "deg", "northing": "m", "easting": "m"}


def hip_records(case_id: str, doc_id: str, distinct: list[hipmod.HipBlock],
                occurrences: list[hipmod.HipBlock]) -> list[SourceRecord]:
    table_id = f"{doc_id}:HIP"
    by_station: dict[str, list[hipmod.HipBlock]] = {}
    for b in occurrences:
        by_station.setdefault(b.station_raw, []).append(b)
    out = []
    for i, d in enumerate(distinct, 1):
        rec = SourceRecord(f"{table_id}:r{i}", "row", table_id, None, i, "HIP", None, config.DATUM_DESIGN,
                           round(d.station_m), round(d.station_m), None, f"HIP {d.station_raw}",
                           extractor=EXTRACTOR, confidence=1.0)
        seen = set()
        for occ in by_station[d.station_raw]:       # first occurrence first: it is the primary evidence
            if occ.page_no in seen:
                continue
            seen.add(occ.page_no)
            rec.assertions.append(_assertion(case_id, doc_id, rec, "hip_station", occ.station_raw,
                                             f"{occ.station_m:.2f}", occ.page_no, occ.header_bbox, "m"))
            for attr, f in occ.fields.items():
                rec.assertions.append(_assertion(case_id, doc_id, rec, attr, f.raw, f.norm, occ.page_no, f.bbox,
                                                 HIP_UNITS.get(attr)))
        out.append(rec)
    return out


def profile_records(case_id: str, doc_id: str, h: pb.Harvest) -> list[SourceRecord]:
    table_id = f"{doc_id}:PROFILE"
    occ: dict[int, list[pb.Station]] = {}
    for st in h.occurrences:
        occ.setdefault(st.chainage_m, []).append(st)
    out = []
    for i, st in enumerate(h.stations, 1):
        rec = SourceRecord(f"{table_id}:r{i}", "row", table_id, None, i, "PROFILE_STATION", "MCW",
                           config.DATUM_DESIGN, st.chainage_m, st.chainage_m, None, None,
                           extractor=EXTRACTOR, confidence=1.0)
        seen: set[tuple[int, str]] = set()
        for o in occ[st.chainage_m]:
            if (o.page_no, "chainage") not in seen:
                seen.add((o.page_no, "chainage"))
                rec.assertions.append(_assertion(case_id, doc_id, rec, "design_chainage", o.chainage_raw,
                                                 str(o.chainage_m), o.page_no, o.bbox, "m"))
            for band, r in o.levels.items():
                if (r.page_no, band) in seen:
                    continue
                seen.add((r.page_no, band))
                rec.assertions.append(_assertion(case_id, doc_id, rec, band, r.value, r.value, r.page_no, r.bbox, "m"))
        out.append(rec)
    return out


def read_drawing(path: Path | str, doc_id: str, case_id: str) -> DrawingResult:
    res = DrawingResult()
    with open_doc(path) as doc:
        for page in doc:
            info = classify_page(page, page.get_text())
            res.pages.append(info)
            progress.page(len(res.pages), doc.page_count)
            if info.kind != "digital":
                continue
            ss = list(spans(page))
            res.hip_occurrences.extend(b for b in hipmod.page_blocks(ss, info.page_no) if b.complete)
            pb.add_page(res.profile, pb.profile_page(ss, info.page_no))
    res.hips = hipmod.distinct(list(res.hip_occurrences))
    if res.hips:
        res.records.extend(hip_records(case_id, doc_id, res.hips, res.hip_occurrences))
        notes = [f"{len(res.hip_occurrences)} blocks drawn, {len(res.hips)} distinct PI stations"]
        conflicts = [c | {"station": b.station_raw} for b in res.hips for c in b.conflicts]
        if conflicts:
            notes.append(f"{len(conflicts)} field values differ between sheets showing the same HIP")
        res.tables.append(DrawingTable(
            f"{doc_id}:HIP", "HIP blocks", len(res.hips),
            {"1": "HIP CH.", **{str(i + 2): a for i, a in enumerate(hipmod.COMPARED)}},
            sorted({b.page_no for b in res.hip_occurrences}), notes))
    h = res.profile
    if h.stations:
        res.records.extend(profile_records(case_id, doc_id, h))
        notes = [f"{len(h.stations)} stations from {len(h.main_pages)} sheets, {h.readings} level readings",
                 f"{h.repeats} stations repeated on overlapping sheets"]
        if h.repeat_conflicts:
            notes.append(f"{len(h.repeat_conflicts)} repeated readings differ from the first sheet")
        if h.service_road_pages:
            notes.append(f"{len(h.service_road_pages)} service-road profile sheets set aside: "
                         + ", ".join(f"p{p}" for p in h.service_road_pages))
        if h.smoothness_disagreements:
            notes.append("FRL label not confirmed by smoothness on "
                         + ", ".join(f"p{p}" for p in h.smoothness_disagreements))
        res.tables.append(DrawingTable(
            f"{doc_id}:PROFILE", "Profile band", len(h.stations),
            {"1": "CHAINAGE", **{str(i + 2): pb.BAND_LABEL[b] for i, b in enumerate(pb.BANDS)}},
            [p.page_no for p in h.main_pages], notes))
    return res
