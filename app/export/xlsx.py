"""XLSX export: findings (verify-first order), passing checks, not evaluable, evidence, coverage."""
from __future__ import annotations

import io
import json

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.export.coverage import coverage
from app.observe.queue import verify_queue

HEAD = Font(bold=True)
FILL = PatternFill("solid", fgColor="F4F5F6")
NOTE = ("Every finding is a reconciliation request to the consultant, not a determination of error. Rupee figures "
        "are potential financial exposure pending reconciliation, priced at the DPR's own RA rates.")


def _sheet(wb, title: str, header: list[str], rows: list[list], widths: list[int]) -> None:
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = HEAD, FILL
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"


def build(con, case_id: str) -> bytes:
    case = con.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    wb = Workbook()
    cover = wb.active
    cover.title = "Case"
    cover.append(["PRAMAAN — " + case["name"]])
    cover["A1"].font = Font(bold=True, size=14)
    cover.append([f"Case {case_id} · project {case['project']}"])
    cover.append([NOTE])
    cover.column_dimensions["A"].width = 120
    q = verify_queue(con, case_id)
    rv = {r["obs_id"]: r for r in con.execute("SELECT * FROM reviews WHERE case_id=?", (case_id,))}
    dec = {"accept": "Accepted", "reject": "Rejected", "ask": "Asked consultant"}
    _sheet(wb, "Findings", ["#", "Severity", "Check", "Finding", "Code clause", "Suggested action", "Confidence",
                            "Band", "Verify first", "Decision", "Officer's note", "Datum", "Summary",
                            "Why confidence is below 1", "Impact", "Priority"],
           [[i["position"], i["o"]["severity"] or "", i["o"]["check_id"], i["o"]["title"], i["o"]["code_clause"] or "",
             i["o"]["suggested_action"] or "", i["o"]["confidence"], i["o"]["confidence_band"],
             "yes" if i["verify_first"] else "",
             dec.get(rv[i["o"]["obs_id"]]["decision"], "") if i["o"]["obs_id"] in rv else "",
             (rv[i["o"]["obs_id"]]["note"] or "") if i["o"]["obs_id"] in rv else "",
             i["o"]["datum"] or "", i["o"]["summary"], "; ".join(i["reasons"]), i["o"]["impact"], i["o"]["priority"]]
            for i in q],
           [5, 11, 8, 60, 34, 56, 10, 8, 8, 16, 30, 9, 90, 40, 16, 10])
    for status, title in (("pass", "Passing checks"), ("unevaluable", "Not evaluable"), ("note", "Looked at, not reported")):
        rows = con.execute("SELECT * FROM observations WHERE case_id=? AND status=? ORDER BY check_id, title",
                           (case_id, status)).fetchall()
        _sheet(wb, title, ["Check", "Datum", "Title", "Summary"],
               [[o["check_id"], o["datum"] or "", o["title"], o["summary"]] for o in rows], [8, 9, 70, 100])
    ev = []
    for i in q:
        for e in json.loads(i["o"]["evidence"] or "[]"):
            ev.append([i["position"], i["o"]["check_id"], e.get("doc") or e.get("doc_id"), e.get("sheet") or "",
                       e.get("cell") or "", e.get("page_no") or "", e.get("bbox") or "", e.get("attribute") or "",
                       "" if e.get("value") is None else str(e.get("value")), e.get("note") or "",
                       e.get("confidence")])
    _sheet(wb, "Evidence", ["Finding #", "Check", "Document", "Sheet", "Cell", "Page", "BBox", "Attribute", "Value",
                            "Note", "Confidence"], ev, [9, 8, 28, 18, 8, 6, 24, 22, 22, 30, 10])
    cov = coverage(con, case_id)
    _sheet(wb, "Coverage", ["Document", "Role", "Pages", "Digital", "Scanned", "Sheets", "Sheets loaded", "Tables",
                            "Quarantined", "Records", "Assertions"],
           [[r["doc"]["filename"], r["doc"]["role_label"] or "", r["pages"], r["digital"], r["scanned"], r["sheets"],
             r["sheets_loaded"], r["tables"], r["quarantined"], r["records"], r["assertions"]] for r in cov["rows"]],
           [50, 22, 8, 8, 8, 8, 12, 8, 11, 10, 11])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
