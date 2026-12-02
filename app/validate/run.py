"""Run every check for a case and store the observations."""
from __future__ import annotations

import sqlite3
import time

from app.validate import (arithmetic, completeness, consistency, divided, drawings, formula, geometry, internal,
                          intervals, passing,
                          quantity, errors, reconcile, schedule_d, template, traffic, units)

CHECKS = [
    ("intervals", intervals.run),
    ("reconcile", reconcile.run),
    ("formula", formula.run),
    ("arithmetic", arithmetic.run),
    ("completeness", completeness.run),
    ("template", template.run),
    ("traffic", traffic.run),
    ("schedule_d", schedule_d.run),
    ("units", units.run),
    ("errors", errors.run),
    ("drawings", drawings.run),
    ("geometry", geometry.run),
    ("divided", divided.run),
    ("quantity", quantity.run),
    ("passing", passing.run),
    ("consistency", consistency.run),
    ("internal", internal.run),
]

COLS = ["obs_id", "case_id", "check_id", "family", "status", "title", "summary", "impact", "priority",
        "confidence", "confidence_band", "datum", "detail", "evidence", "severity", "code_clause",
        "suggested_action"]


def run_all(con: sqlite3.Connection, case_id: str) -> dict:
    rows, timings = [], {}
    for name, fn in CHECKS:
        t0 = time.time()
        for o in fn(con, case_id):
            d = o.finalize()
            d["case_id"] = case_id
            rows.append(d)
        timings[name] = round(time.time() - t0, 2)
    # a check may emit the same observation twice through two routes; keep one
    uniq = {r["obs_id"]: r for r in rows}
    con.execute("DELETE FROM observations WHERE case_id=?", (case_id,))
    con.executemany(f"INSERT INTO observations({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                    [tuple(r[c] for c in COLS) for r in uniq.values()])
    con.commit()
    counts: dict[str, int] = {}
    for r in uniq.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"counts": counts, "seconds": timings}
