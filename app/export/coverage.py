"""Coverage: what PRAMAAN read, what it set aside, and what it could not evaluate."""
from __future__ import annotations

import json
import re
from collections import defaultdict


def coverage(con, case_id: str) -> dict:
    docs = [dict(d) for d in con.execute("SELECT * FROM documents WHERE case_id=? ORDER BY uploaded_at", (case_id,))]
    pages: dict[str, dict[str, int]] = defaultdict(dict)
    for r in con.execute("SELECT p.doc_id, p.kind, COUNT(*) n FROM pages p JOIN documents d ON d.doc_id=p.doc_id"
                         " WHERE d.case_id=? GROUP BY p.doc_id, p.kind", (case_id,)):
        pages[r["doc_id"]][r["kind"]] = r["n"]
    sheets = {r["doc_id"]: r for r in con.execute(
        "SELECT s.doc_id, COUNT(*) n, SUM(s.loaded) loaded, SUM(s.n_tables) tables, SUM(s.n_quarantined) quarantined,"
        " SUM(s.n_error) errors FROM sheets s JOIN documents d ON d.doc_id=s.doc_id WHERE d.case_id=?"
        " GROUP BY s.doc_id", (case_id,))}
    pdf_tables = {r["doc_id"]: r for r in con.execute(
        "SELECT t.doc_id, COUNT(*) n, SUM(t.status='ok') ok FROM sheet_tables t JOIN documents d ON d.doc_id=t.doc_id"
        " WHERE d.case_id=? AND d.kind<>'xlsx' GROUP BY t.doc_id", (case_id,))}
    assertions = dict(con.execute("SELECT doc_id, COUNT(*) FROM assertions WHERE case_id=? GROUP BY doc_id",
                                  (case_id,)).fetchall())
    records = dict(con.execute("SELECT doc_id, COUNT(*) FROM records WHERE case_id=? GROUP BY doc_id",
                               (case_id,)).fetchall())
    rows = []
    for d in docs:
        pk = pages.get(d["doc_id"], {})
        s = sheets.get(d["doc_id"])
        t = pdf_tables.get(d["doc_id"])
        rows.append(dict(doc=d, pages=sum(pk.values()), digital=pk.get("digital", 0), scanned=pk.get("scanned", 0),
                         blank=pk.get("blank", 0), sheets=s["n"] if s else 0, sheets_loaded=(s["loaded"] or 0) if s else 0,
                         tables=(s["tables"] if s else 0) or (t["n"] if t else 0),
                         quarantined=(s["quarantined"] if s else 0) or ((t["n"] - t["ok"]) if t else 0),
                         errors=(s["errors"] or 0) if s else 0, records=records.get(d["doc_id"], 0),
                         assertions=assertions.get(d["doc_id"], 0)))
    not_digital = [dict(r) for r in con.execute(
        "SELECT p.doc_id, d.filename, p.page_no, p.kind, p.n_chars, p.image_frac FROM pages p JOIN documents d"
        " ON d.doc_id=p.doc_id WHERE d.case_id=? AND p.kind<>'digital' ORDER BY d.filename, p.page_no", (case_id,))]
    checks: dict[str, dict[str, int]] = defaultdict(lambda: {"finding": 0, "pass": 0, "unevaluable": 0, "note": 0})
    for r in con.execute("SELECT check_id, status, COUNT(*) n FROM observations WHERE case_id=? GROUP BY check_id,"
                         " status", (case_id,)):
        checks[r["check_id"]][r["status"]] = r["n"]
    unevaluable = [dict(o) for o in con.execute(
        "SELECT obs_id, check_id, title, summary FROM observations WHERE case_id=? AND status='unevaluable'"
        " ORDER BY check_id, title", (case_id,))]
    notes = [dict(o) for o in con.execute(
        "SELECT obs_id, check_id, title, summary FROM observations WHERE case_id=? AND status='note'"
        " ORDER BY check_id, title", (case_id,))]
    unloaded = [dict(r) for r in con.execute(
        "SELECT d.filename, s.sheet, s.n_cells, s.n_tables FROM sheets s JOIN documents d ON d.doc_id=s.doc_id"
        " WHERE d.case_id=? AND s.loaded=0 AND s.n_cells>0 ORDER BY d.filename, s.sheet_index", (case_id,))]
    empty_sheets = [dict(r) for r in con.execute(
        "SELECT d.filename, s.sheet FROM sheets s JOIN documents d ON d.doc_id=s.doc_id"
        " WHERE d.case_id=? AND s.loaded=0 AND COALESCE(s.n_cells, 0)=0 ORDER BY d.filename, s.sheet_index", (case_id,))]
    quarantined = [dict(r) for r in con.execute(
        "SELECT t.table_id, t.doc_id, d.role_label, d.filename, t.sheet, t.pages, t.n_data_rows, t.reasons"
        " FROM sheet_tables t JOIN documents d ON d.doc_id=t.doc_id WHERE d.case_id=? AND t.status<>'ok'"
        " ORDER BY d.filename, t.table_id", (case_id,))]
    for q in quarantined:
        q["reasons"] = "; ".join(json.loads(q["reasons"] or "[]"))
    # "N rounding differences" as each A-02 note states it, summed — the count is the check's, not ours
    rounding = sum(int(m.group(1)) for o in notes for m in [re.search(r"(\d+) rounding differences", o["title"])] if m)
    tot = dict(documents=len(docs), pages=sum(r["pages"] for r in rows), scanned=sum(r["scanned"] for r in rows),
               blank=sum(r["blank"] for r in rows), sheets=sum(r["sheets"] for r in rows),
               sheets_loaded=sum(r["sheets_loaded"] for r in rows), assertions=sum(r["assertions"] for r in rows),
               checks=len(checks), slides=sum(1 for p in not_digital if p["kind"] == "slide"),
               tables=sum(r["tables"] for r in rows), quarantined=len(quarantined), rounding=rounding,
               digital=sum(r["digital"] for r in rows))
    return dict(rows=rows, not_digital=not_digital, quarantined=quarantined, checks=dict(sorted(checks.items())), unevaluable=unevaluable, notes=notes,
                unloaded=unloaded, empty_sheets=empty_sheets, total=tot)
