"""Persistence and queries for cases, documents, sheets, assertions and entities."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from pathlib import Path

from app import config, db
from app.drawings.load import DrawingResult, is_drawing, read_drawing
from app.ingest.classify import classify_document
from app.ingest.load import SourceRecord, load_records, records_from_tables
from app.ingest.measurement import load_measurements, load_priced
from app.ingest.pdf import PdfResult, read_pdf
from app.ingest.pptx import read_pptx
from app.ingest.workbook import SheetProfile, Table, profile_workbook
from app.model.resolve import resolve_all


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def create_case(con: sqlite3.Connection, name: str, project: str = config.PROJECT_CODE,
                case_id: str | None = None) -> str:
    cid = case_id or new_id("case")
    con.execute("INSERT INTO cases(case_id, name, project) VALUES (?,?,?)", (cid, name, project))
    db.seed_datum_map(con, cid)
    con.commit()
    return cid


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stable_doc_id(con: sqlite3.Connection, case_id: str, filename: str) -> str:
    """doc_id from the case and the filename, not a random uuid. doc_id prefixes every table_id,
    record_id and assertion_id, and those feed sort orders, entity resolution and observation ids —
    a random id made two ingests of the same files differ. A re-upload of the same name gets #2, #3…"""
    base = "doc_" + hashlib.sha1(f"{case_id}|{filename}".encode()).hexdigest()[:10]
    did, n = base, 1
    while con.execute("SELECT 1 FROM documents WHERE doc_id=?", (did,)).fetchone():
        n += 1
        did = f"{base}_{n}"
    return did


def add_document(con: sqlite3.Connection, case_id: str, path: Path, filename: str | None = None) -> str:
    did = stable_doc_id(con, case_id, filename or path.name)
    kind = path.suffix.lower().lstrip(".")
    con.execute("INSERT INTO documents(doc_id, case_id, filename, path, kind, sha256) VALUES (?,?,?,?,?,?)",
                (did, case_id, filename or path.name, str(path), kind, sha256(path)))
    con.commit()
    return did


def ingest_document(con: sqlite3.Connection, case_id: str, doc_id: str, validate: bool = True) -> dict:
    """Read one document (xlsx / pdf / pptx), store its assertions, re-resolve, re-validate."""
    doc = con.execute("SELECT * FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
    stats: dict = {}
    try:
        if doc["kind"] == "xlsx":
            profiles, sheet_rows = profile_workbook(doc["path"], doc_id)
            _store_profiles(con, doc_id, profiles)
            records, loaded = load_records(case_id, doc_id, profiles)
            mrecs, mloaded = load_measurements(case_id, doc_id, sheet_rows)
            records += mrecs
            loaded += mloaded
            precs, ploaded = load_priced(case_id, doc_id, sheet_rows)
            records += precs
            loaded += [x for x in ploaded if x not in loaded]
            con.executemany("UPDATE sheets SET loaded=1 WHERE doc_id=? AND sheet=?", [(doc_id, s) for s in loaded])
            first_text = " ".join(p.sheet for p in profiles)
            stats.update(sheets=len(profiles), sheets_loaded=len(loaded))
        elif doc["kind"] == "pdf" and is_drawing(doc["filename"]):
            dres = read_drawing(doc["path"], doc_id, case_id)
            _store_pages(con, doc_id, PdfResult(pages=dres.pages))
            _store_drawing_tables(con, doc_id, dres)
            records = dres.records
            first_text = dres.pages[0].text if dres.pages else ""
            kinds = {}
            for pg in dres.pages:
                kinds[pg.kind] = kinds.get(pg.kind, 0) + 1
            stats.update(pages=len(dres.pages), page_kinds=kinds, hip_blocks=len(dres.hips),
                         profile_stations=len(dres.profile.stations))
        elif doc["kind"] == "kmz":
            from app.ingest.kmz import kmz_records, read_kmz
            kres = read_kmz(doc["path"])
            records = kmz_records(case_id, doc_id, kres)
            first_text = kres.kml_name
            stats.update(markers=len(kres.markers), unnamed_points=kres.unnamed_points,
                         linestrings=kres.linestrings)
        elif doc["kind"] in ("pdf", "pptx"):
            res = read_pdf(doc["path"], doc_id) if doc["kind"] == "pdf" else read_pptx(doc["path"], doc_id)
            _store_pages(con, doc_id, res)
            records = records_from_tables(case_id, doc_id, res.tables, doc["kind"])
            first_text = res.pages[0].text if res.pages else ""
            kinds: dict[str, int] = {}
            for pg in res.pages:
                kinds[pg.kind] = kinds.get(pg.kind, 0) + 1
            stats.update(pages=len(res.pages), page_kinds=kinds, tables=len(res.tables))
        else:
            raise ValueError(f"unsupported document kind: {doc['kind']}")
        role, label = classify_document(doc["filename"], first_text)
        con.execute("UPDATE documents SET role=?, role_label=? WHERE doc_id=?", (role, label, doc_id))
        _store_records(con, case_id, doc_id, records)
        con.execute("UPDATE documents SET status='loaded', error=NULL WHERE doc_id=?", (doc_id,))
        con.commit()
    except Exception as exc:  # recorded, then re-raised: a failed load is never silent
        con.rollback()
        con.execute("UPDATE documents SET status='failed', error=? WHERE doc_id=?", (repr(exc), doc_id))
        con.commit()
        raise
    stats.update(rebuild_entities(con, case_id))
    stats.update(records=len(records), role=role)
    if validate:
        from app.validate.run import run_all
        stats["observations"] = run_all(con, case_id)
    return stats


# Day 1 name, kept for the CLI and tests.
ingest_workbook = ingest_document


def _store_profiles(con: sqlite3.Connection, doc_id: str, profiles: list[SheetProfile]) -> None:
    con.execute("DELETE FROM sheets WHERE doc_id=?", (doc_id,))
    con.execute("DELETE FROM sheet_tables WHERE doc_id=?", (doc_id,))
    for p in profiles:
        nq = sum(1 for t in p.tables if t.status != "ok")
        con.execute(
            "INSERT INTO sheets(doc_id, sheet, sheet_index, max_row, max_col, n_cells, n_numeric, n_text,"
            " n_error, error_cells, pair_kind, pair_with, n_tables, n_quarantined) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (doc_id, p.sheet, p.index, p.max_row, p.max_col, p.n_cells, p.n_numeric, p.n_text, p.n_error,
             json.dumps(p.error_cells), p.pair_kind, p.pair_with, len(p.tables), nq))
        for t in p.tables:
            _store_table(con, doc_id, p.sheet, t)


def _store_table(con: sqlite3.Connection, doc_id: str, where: str, t: Table) -> None:
    f, l = t.first_last()
    pages = sorted({c.page for r in t.records for c in r.cells.values() if c.page is not None})
    con.execute(
        "INSERT INTO sheet_tables(table_id, doc_id, sheet, header_rows, first_data_row, last_data_row,"
        " n_data_rows, headers, status, reasons, notes, pages) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (t.table_id, doc_id, where, json.dumps(t.header_rows), f, l, len(t.data_records),
         json.dumps({str(k): v for k, v in t.headers.items()}), t.status,
         json.dumps(t.reasons), json.dumps(t.notes), json.dumps(pages) if pages else None))


def _store_pages(con: sqlite3.Connection, doc_id: str, res: PdfResult) -> None:
    con.execute("DELETE FROM pages WHERE doc_id=?", (doc_id,))
    con.execute("DELETE FROM sheet_tables WHERE doc_id=?", (doc_id,))
    con.executemany("INSERT INTO pages(doc_id, page_no, kind, n_chars, n_images, image_frac, text) VALUES (?,?,?,?,?,?,?)",
                    [(doc_id, p.page_no, p.kind, p.n_chars, p.n_images, p.image_frac, p.text) for p in res.pages])
    for t in res.tables:
        _store_table(con, doc_id, t.table_id.split(":", 1)[1], t)


def _store_drawing_tables(con: sqlite3.Connection, doc_id: str, res: DrawingResult) -> None:
    for t in res.tables:
        con.execute(
            "INSERT INTO sheet_tables(table_id, doc_id, sheet, header_rows, first_data_row, last_data_row,"
            " n_data_rows, headers, status, reasons, notes, pages) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (t.table_id, doc_id, t.name, json.dumps([]), 1, t.n_rows, t.n_rows, json.dumps(t.headers), "ok",
             json.dumps([]), json.dumps(t.notes), json.dumps(t.pages)))


ASSERTION_COLS = ["assertion_id", "case_id", "entity_key", "entity_type", "alignment", "section", "datum",
                  "ch_from_m", "ch_to_m", "attribute", "value_raw", "value_norm", "unit", "doc_id", "page_no",
                  "sheet", "cell", "table_id", "row_no", "bbox", "extractor", "confidence", "record_id"]
RECORD_COLS = ["record_id", "case_id", "doc_id", "kind", "table_id", "sheet", "row_no", "entity_type", "section",
               "datum", "ch_from_m", "ch_to_m", "local_id", "label", "converted", "extractor", "confidence"]


def _store_records(con: sqlite3.Connection, case_id: str, doc_id: str, records: list[SourceRecord]) -> None:
    con.execute("DELETE FROM assertions WHERE case_id=? AND doc_id=?", (case_id, doc_id))
    con.execute("DELETE FROM records WHERE case_id=? AND doc_id=?", (case_id, doc_id))
    rows = []
    for rec in records:
        for a in rec.assertions:
            a = dict(a)
            where = a["cell"] or f"p{a['page_no']}"
            a["assertion_id"] = f"{rec.record_id}:{where}:{a['attribute']}"
            a["entity_key"] = None
            rows.append(tuple(a.get(c) for c in ASSERTION_COLS))
    con.executemany(f"INSERT INTO assertions({','.join(ASSERTION_COLS)}) VALUES ({','.join('?' * len(ASSERTION_COLS))})",
                    rows)
    con.executemany(f"INSERT INTO records({','.join(RECORD_COLS)}) VALUES ({','.join('?' * len(RECORD_COLS))})",
                    [(r.record_id, case_id, doc_id, r.kind, r.table_id, r.sheet, r.row_no, r.entity_type, r.section,
                      r.datum, r.ch_from, r.ch_to, r.local_id, r.label, int(r.converted), r.extractor, r.confidence)
                     for r in records])


def load_case_records(con: sqlite3.Connection, case_id: str) -> list[SourceRecord]:
    return [SourceRecord(r["record_id"], r["kind"], r["table_id"], r["sheet"], r["row_no"], r["entity_type"],
                         r["section"], r["datum"], r["ch_from_m"], r["ch_to_m"], r["local_id"], r["label"],
                         bool(r["converted"]), extractor=r["extractor"], confidence=r["confidence"])
            for r in con.execute("SELECT * FROM records WHERE case_id=?", (case_id,))]


def rebuild_entities(con: sqlite3.Connection, case_id: str) -> dict:
    """(Re)run resolution over every stored record of the case. No file is re-read."""
    records = load_case_records(con, case_id)
    entities, resolutions = resolve_all(records)
    con.execute("DELETE FROM entities WHERE case_id=?", (case_id,))
    con.execute("DELETE FROM resolutions WHERE case_id=?", (case_id,))
    con.executemany("INSERT INTO resolutions(case_id, record_id, entity_key, tier, score, reason) VALUES (?,?,?,?,?,?)",
                    [(case_id, r.record_id, r.entity_key, r.tier, r.score, r.reason) for r in resolutions])
    con.executemany("UPDATE assertions SET entity_key=? WHERE case_id=? AND record_id=?",
                    [(r.entity_key, case_id, r.record_id) for r in resolutions])
    lo, hi = config.PROJECT_EXTENT_DESIGN
    counts = {row["entity_key"]: row["n"] for row in con.execute(
        "SELECT entity_key, COUNT(*) n FROM assertions WHERE case_id=? GROUP BY entity_key", (case_id,))}
    rows = []
    for e in entities.values():
        in_ext = None
        if e.ch_from is not None and e.datum == config.DATUM_DESIGN:
            in_ext = int(lo <= e.ch_from <= hi and lo <= (e.ch_to or e.ch_from) <= hi)
        rows.append((e.key, case_id, e.entity_type, e.family, config.DEFAULT_ALIGNMENT, e.section, e.datum,
                     e.ch_from, e.ch_to, e.local_id, e.label, in_ext, len(e.records), counts.get(e.key, 0)))
    con.executemany("INSERT INTO entities(entity_key, case_id, entity_type, family, alignment, section, datum,"
                    " ch_from_m, ch_to_m, local_id, label, in_extent, n_records, n_assertions)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.commit()
    tiers: dict[str, int] = {}
    for r in resolutions:
        tiers[r.tier] = tiers.get(r.tier, 0) + 1
    return {"entities": len(entities), "resolutions": len(resolutions), "tiers": tiers}


# ---- queries ---------------------------------------------------------------

def list_cases(con):
    return con.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM documents d WHERE d.case_id=c.case_id) n_docs,"
        " (SELECT COUNT(*) FROM entities e WHERE e.case_id=c.case_id) n_entities,"
        " (SELECT COUNT(*) FROM assertions a WHERE a.case_id=c.case_id) n_assertions"
        " FROM cases c ORDER BY created_at DESC").fetchall()


def case_summary(con, case_id: str) -> dict:
    case = con.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    docs = con.execute("SELECT * FROM documents WHERE case_id=? ORDER BY uploaded_at", (case_id,)).fetchall()
    sheets = con.execute(
        "SELECT s.* FROM sheets s JOIN documents d ON d.doc_id=s.doc_id WHERE d.case_id=? ORDER BY d.filename, sheet_index",
        (case_id,)).fetchall()
    tables = con.execute(
        "SELECT t.* FROM sheet_tables t JOIN documents d ON d.doc_id=t.doc_id WHERE d.case_id=? ORDER BY d.filename, t.sheet",
        (case_id,)).fetchall()
    by_type = con.execute(
        "SELECT entity_type, COUNT(*) n, SUM(n_assertions) na, SUM(CASE WHEN in_extent=0 THEN 1 ELSE 0 END) out_ext"
        " FROM entities WHERE case_id=? GROUP BY entity_type ORDER BY n DESC", (case_id,)).fetchall()
    tiers = con.execute("SELECT tier, COUNT(*) n FROM resolutions WHERE case_id=? GROUP BY tier ORDER BY tier",
                        (case_id,)).fetchall()
    datum = con.execute("SELECT * FROM datum_map WHERE case_id=?", (case_id,)).fetchall()
    obs_counts = dict(con.execute("SELECT status, COUNT(*) FROM observations WHERE case_id=? GROUP BY status",
                                  (case_id,)).fetchall())
    top = list_observations(con, case_id, "finding")[:6]
    page_counts = {r["doc_id"]: r for r in con.execute(
        "SELECT doc_id, COUNT(*) n, SUM(kind='scanned') scanned FROM pages GROUP BY doc_id")}
    return dict(case=case, docs=docs, sheets=sheets, tables=tables, by_type=by_type, tiers=tiers, datum=datum,
                obs_counts=obs_counts, top=top, page_counts=page_counts)


def list_entities(con, case_id: str, entity_type: str | None = None, q: str | None = None,
                  limit: int = 200, offset: int = 0, include_keyed: bool = True):
    where = ["case_id=?"]
    args: list = [case_id]
    if entity_type:
        where.append("entity_type=?")
        args.append(entity_type)
    if q:
        where.append("(entity_key LIKE ? OR label LIKE ? OR local_id LIKE ?)")
        args += [f"%{q}%"] * 3
    if not include_keyed:
        where.append("ch_from_m IS NOT NULL")
    sql = (f"SELECT * FROM entities WHERE {' AND '.join(where)}"
           " ORDER BY ch_from_m IS NULL, ch_from_m, ch_to_m, entity_type, entity_key LIMIT ? OFFSET ?")
    total = con.execute(f"SELECT COUNT(*) FROM entities WHERE {' AND '.join(where)}", args).fetchone()[0]
    return con.execute(sql, args + [limit, offset]).fetchall(), total


def entity_detail(con, case_id: str, key: str):
    e = con.execute("SELECT * FROM entities WHERE case_id=? AND entity_key=?", (case_id, key)).fetchone()
    a = con.execute("SELECT * FROM assertions WHERE case_id=? AND entity_key=? ORDER BY sheet, row_no, cell",
                    (case_id, key)).fetchall()
    r = con.execute("SELECT * FROM resolutions WHERE case_id=? AND entity_key=? ORDER BY record_id",
                    (case_id, key)).fetchall()
    return e, a, r


PRIORITY_ORDER = "CASE priority WHEN 'CRITICAL' THEN 0 WHEN 'MAJOR' THEN 1 WHEN 'MINOR' THEN 2 ELSE 3 END"
STATUS_ORDER = "CASE status WHEN 'finding' THEN 0 WHEN 'pass' THEN 1 ELSE 2 END"


def list_observations(con, case_id: str, status: str | None = None):
    """Findings first; within a band, priority then confidence. The two axes are sorted, never multiplied."""
    where, args = "case_id=?", [case_id]
    if status:
        where += " AND status=?"
        args.append(status)
    return con.execute(f"SELECT * FROM observations WHERE {where}"
                       f" ORDER BY {STATUS_ORDER}, {PRIORITY_ORDER}, confidence DESC, check_id, title", args).fetchall()
