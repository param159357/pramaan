"""Read helpers shared by the checks. Everything comes back with its provenance."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from app.ingest.pdf import to_number


@dataclass
class Row:
    record_id: str
    row_no: int
    kind: str
    entity_type: str
    entity_key: str | None
    attrs: dict[str, dict] = field(default_factory=dict)   # attribute → assertion row (dict)

    def value(self, attr: str):
        a = self.attrs.get(attr)
        return None if a is None else a["value_norm"]

    def num(self, attr: str) -> float | None:
        a = self.attrs.get(attr)
        return None if a is None else to_number(a["value_norm"] if a["value_norm"] is not None else a["value_raw"])

    def text(self, attr: str) -> str | None:
        a = self.attrs.get(attr)
        return None if a is None or a["value_raw"] is None else str(a["value_raw"])


@dataclass
class TableData:
    table_id: str
    doc_id: str
    doc: str              # document label (role label or filename)
    where: str            # sheet name, or 'p14:T2' / 's25:T1'
    headers: dict
    rows: list[Row]

    @property
    def label(self) -> str:
        return f"{self.doc} · {self.where}"


def doc_labels(con: sqlite3.Connection, case_id: str) -> dict[str, str]:
    return {r["doc_id"]: (r["role_label"] or r["filename"]) for r in con.execute(
        "SELECT doc_id, filename, role_label FROM documents WHERE case_id=?", (case_id,))}


def tables(con: sqlite3.Connection, case_id: str, entity_types: set[str] | None = None) -> list[TableData]:
    """Every loaded table of the case, rows in order, each cell an assertion with provenance."""
    labels = doc_labels(con, case_id)
    kinds = {r["record_id"]: r["kind"] for r in con.execute(
        "SELECT record_id, kind FROM records WHERE case_id=?", (case_id,))}
    meta = {r["table_id"]: r for r in con.execute(
        "SELECT t.table_id, t.sheet, t.headers FROM sheet_tables t JOIN documents d ON d.doc_id=t.doc_id"
        " WHERE d.case_id=?", (case_id,))}
    by_table: dict[str, dict[str, Row]] = defaultdict(dict)
    docs: dict[str, str] = {}
    sql = "SELECT * FROM assertions WHERE case_id=?"
    args: list = [case_id]
    if entity_types:
        sql += f" AND entity_type IN ({','.join('?' * len(entity_types))})"
        args += sorted(entity_types)
    for a in con.execute(sql + " ORDER BY table_id, row_no", args):
        a = dict(a)
        a["doc"] = labels.get(a["doc_id"], a["doc_id"])
        t = a["table_id"]
        if t is None:                    # an assertion read outside any table has no row to belong to
            continue
        docs[t] = a["doc_id"]
        row = by_table[t].get(a["record_id"])
        if row is None:
            row = Row(a["record_id"], a["row_no"], kinds.get(a["record_id"], "row"), a["entity_type"], a["entity_key"])
            by_table[t][a["record_id"]] = row
        row.attrs[a["attribute"]] = a
    out = []
    import json
    for t, rows in by_table.items():
        m = meta.get(t)
        where = m["sheet"] if m else t.split(":", 1)[-1]
        headers = json.loads(m["headers"]) if m and m["headers"] else {}
        out.append(TableData(t, docs[t], labels.get(docs[t], docs[t]), where, headers,
                             sorted(rows.values(), key=lambda r: r.row_no)))
    return sorted(out, key=lambda t: (t.doc, t.table_id))


def curve_report_gap(con: sqlite3.Connection, case_id: str) -> str | None:
    """Why the Curve Report's horizontal curves are missing, if they are; None when they were read.

    A check that needs the curves must say which of the two it is: the workbook is not in the case, or it is
    loaded but its curve table was not recognised (a renamed column header). 'No Curve Report loaded' when the
    workbook is sitting in the case is a false statement, and silence is worse.
    """
    doc = con.execute("SELECT COALESCE(role_label, filename) FROM documents WHERE case_id=? AND role='CURVE_REPORT'"
                      " AND status='loaded'", (case_id,)).fetchone()
    if not doc:
        return "no Curve Report loaded"
    n = con.execute("SELECT COUNT(DISTINCT record_id) FROM assertions WHERE case_id=? AND entity_type='HORIZONTAL_CURVE'"
                    " AND attribute='radius'", (case_id,)).fetchone()[0]
    if n:
        return None
    return (f"{doc[0]} is loaded, but no horizontal curve with a radius was read from it — the 'HCR Data' column "
            f"headers were not recognised")
