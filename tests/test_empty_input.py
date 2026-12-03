"""No check may PASS on data it does not have.

A PASS is a claim: "I looked at these items and every one is right". With nothing looked at, the honest answer
is not-evaluable ("insufficient data"), never pass — "0 of 0 agree" is not a pass. The gate counts passes, so a
check that passes on nothing inflates the number shown to the reviewer. RL-01 did exactly this when the Curve
Report's radius column went unread ("R_min 0/0"); a sweep of every check found P-09, R-12, P-17, TPL-01, T-09 and
T-10 doing the same, and quantity crashing on a side-block value with no value cell.

Four kinds of thin input, every check in app.validate.run.CHECKS run on each:
  1. no documents and no assertions
  2. one document per role, blank pages, no rows, the source files gone (checks that read the file itself
     — T-09, I-07 — must not find it)
  3. one assertion of each kind the checks read, nothing else
  4. the real documents with one column the checks need removed (needs samples/): no PASS that exists only
     because the column vanished — a zero-count pass, or a pass where the full case reports a finding

Permanent: a new check that passes on nothing fails this file.
"""
from __future__ import annotations

import re
import sqlite3

import pytest

from app import db
from app.validate.run import CHECKS

CASE = "c-empty"
ROLE_KINDS = {"CURVE_REPORT": "xlsx", "COST_ESTIMATE": "xlsx", "PATSC": "pptx", "ALIGNMENT": "kmz"}
ROLES = ["TCS_SCHEDULE", "SCHEDULE_A", "SCHEDULE_B", "SCHEDULE_C", "SCHEDULE_D", "PATSC", "COST_ESTIMATE",
         "CURVE_REPORT", "DPR", "PAVEMENT", "TRAFFIC", "PLAN_PROFILE", "ROAD_FURNITURE", "ALIGNMENT"]
# a pass whose title counts nothing: 'all 0', '0 of 0', '0/0', '(0 sheets)', '0 values'
ZERO_COUNT = re.compile(r"\b(?:all|across|on|of|in|at)\s+0\b|\b0\s*/\s*0\b|\(0 \w+\)"
                        r"|\b0 (?:values|groups|rows|curves|pages|items|sheets)\b")
# in any observation, pass or finding: a statement about nothing ('0 of 0 curves are designed below …')
ZERO_OF_ZERO = re.compile(r"\b0 of 0\b|\b0\s*/\s*0\b")


def _db(tmp_path) -> sqlite3.Connection:
    p = db.init_db(tmp_path / "pramaan.db")
    con = db.connect(p)
    con.execute("INSERT INTO cases(case_id, name, project) VALUES (?, 'empty', 'NH-753B')", (CASE,))
    con.commit()
    return con


def _docs(con, tmp_path) -> dict[str, str]:
    out = {}
    for i, role in enumerate(ROLES):
        doc_id, kind = f"d{i}", ROLE_KINDS.get(role, "pdf")
        con.execute("INSERT INTO documents(doc_id, case_id, filename, path, kind, status, role, role_label)"
                    " VALUES (?,?,?,?,?, 'loaded', ?, ?)",
                    (doc_id, CASE, f"{role}.{kind}", str(tmp_path / f"gone_{role}.{kind}"), kind, role, role.title()))
        if kind == "pdf":
            con.executemany("INSERT INTO pages(doc_id, page_no, kind, n_chars, text) VALUES (?,?,'digital',0,'')",
                            [(doc_id, n) for n in range(1, 4)])
        out[role] = doc_id
    con.commit()
    return out


def _passes(con, case_id=CASE) -> list[tuple[str, str]]:
    out = []
    for name, fn in CHECKS:
        try:
            obs = list(fn(con, case_id))
        except Exception as exc:            # a crash on thin input is a defect too
            pytest.fail(f"check module '{name}' crashed on thin input: {type(exc).__name__}: {exc}")
        out += [(o.check_id, o.title) for o in obs if o.status == "pass"]
    return out


def test_no_documents_no_assertions_gives_no_pass(tmp_path):
    con = _db(tmp_path)
    assert _passes(con) == []


def test_documents_with_blank_pages_and_no_rows_give_no_pass(tmp_path):
    con = _db(tmp_path)
    _docs(con, tmp_path)
    assert _passes(con) == []


# one assertion of each kind the checks read (entity type, attribute, value, role of the document)
ONE = [
    ("HORIZONTAL_CURVE", "radius", "301.000m", "CURVE_REPORT"),
    ("HORIZONTAL_CURVE", "design_speed", "80 km/h", "CURVE_REPORT"),
    ("HIP", "superelevation_pct", "5", "PLAN_PROFILE"),
    ("HIP", "radius_m", "400", "PLAN_PROFILE"),
    ("PVI", "pvi_elevation", "101.25", "CURVE_REPORT"),
    ("PRICED_ROW", "quantity", "120", "COST_ESTIMATE"),
    ("PRICED_ROW", "rate", "1811.39", "COST_ESTIMATE"),
    ("EARTHWORK_STATION", "cut_volume_cu_m", "12.5", "COST_ESTIMATE"),
    ("SHEET_TOTAL", "value", "1252034.5", "COST_ESTIMATE"),
    ("SHEET_TOTAL", "label", "Total Cut", "COST_ESTIMATE"),
    ("MEASURE_INPUT", "length", "3776", "COST_ESTIMATE"),
    ("TCS_INTERVAL", "ch_from", "116670", "TCS_SCHEDULE"),
    ("STRUCTURE", "design_chainage", "133100", "SCHEDULE_B"),
]


@pytest.mark.parametrize("etype, attr, value, role", ONE, ids=[f"{e}.{a}" for e, a, _, _ in ONE])
def test_one_assertion_gives_no_pass(tmp_path, etype, attr, value, role):
    con = _db(tmp_path)
    docs = _docs(con, tmp_path)
    con.execute("INSERT INTO assertions(assertion_id, case_id, entity_key, entity_type, datum, attribute, value_raw,"
                " value_norm, doc_id, sheet, cell, row_no, record_id, page_no, table_id) VALUES"
                " ('a1', ?, 'k1', ?, 'DESIGN', ?, ?, ?, ?, 'Sheet1', 'B2', 2, 'r1', 1, 'd:Sheet1:T1')",
                (CASE, etype, attr, value, value, docs[role]))
    con.commit()
    assert _passes(con) == []


# ---- 4. the real documents, one needed column removed ---------------------------------------------------

def _copy(con) -> sqlite3.Connection:
    mem = sqlite3.connect(":memory:")
    mem.row_factory = sqlite3.Row
    con.backup(mem)
    return mem


def _status(con, case_id) -> dict[tuple, set]:
    out: dict[tuple, set] = {}
    for name, fn in CHECKS:
        for o in fn(con, case_id):
            out.setdefault((o.check_id, o.key), set()).add(o.status)
    return out


def _false_passes(con, case_id, base) -> list[str]:
    bad = []
    for name, fn in CHECKS:
        try:
            obs = list(fn(con, case_id))
        except Exception as exc:
            return [f"'{name}' crashed: {type(exc).__name__}: {exc}"]
        for o in obs:
            if ZERO_OF_ZERO.search(o.title + " " + o.summary):
                bad.append(f"{o.check_id} ({o.status}) states a count over nothing: {o.title[:100]}")
            if o.status != "pass":
                continue
            was = base.get((o.check_id, o.key), set())
            if ZERO_COUNT.search(o.title) or (was and "pass" not in was):
                bad.append(f"{o.check_id}: {o.title} (full case: {sorted(was) or '-'})")
    return bad


@pytest.fixture(scope="module")
def drawings_base(drawings_case):
    _, case_id, con, _ = drawings_case
    return con, case_id, _status(con, case_id)


@pytest.fixture(scope="module")
def cost_base(cost_case):
    _, case_id, con = cost_case
    return con, case_id, _status(con, case_id)


@pytest.mark.parametrize("attr", ["radius", "design_speed", "minimum_radius", "radius_m", "design_speed_kmph",
                                  "superelevation_pct", "pvi_elevation", "pvi_station", "hip_station",
                                  "grade_in", "grade_out", "pi_station"])
def test_drawings_case_without_a_column_gives_no_false_pass(drawings_base, attr):
    con, case_id, base = drawings_base
    mem = _copy(con)
    mem.execute("DELETE FROM assertions WHERE case_id=? AND attribute=?", (case_id, attr))
    mem.commit()
    assert _false_passes(mem, case_id, base) == []


@pytest.mark.parametrize("attr", ["quantity", "rate", "amount_rs", "value", "length", "boq_item", "ch_from", "ch_to",
                                  "tcs_code", "block", "length_m"])
def test_cost_case_without_a_column_gives_no_false_pass(cost_base, attr):
    con, case_id, base = cost_base
    mem = _copy(con)
    mem.execute("DELETE FROM assertions WHERE case_id=? AND attribute=?", (case_id, attr))
    mem.commit()
    assert _false_passes(mem, case_id, base) == []
