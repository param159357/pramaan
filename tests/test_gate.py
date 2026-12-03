"""The answer-sheet gate (app/gate.py, docs/EXPECTED.yaml): a PASS must say how many items it checked."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from app import db
from app.gate import FAIL, PASS, evaluate, load_expected

EXPECTED = Path(__file__).resolve().parent.parent / "docs" / "EXPECTED.yaml"


def _con(tmp_path, title):
    con = db.connect(db.init_db(tmp_path / "g.db"))
    con.execute("INSERT INTO observations(obs_id, case_id, check_id, family, status, title, summary, detail)"
                " VALUES ('o1', 'c', 'X-01', 'internal', 'pass', ?, '', '{}')", (title,))
    con.commit()
    return con


def test_every_pass_entry_pins_a_count():
    """Static guard on the answer sheet: each PASS probe requires at least one figure."""
    loose = [c["id"] for c in load_expected(EXPECTED)
             if c["kind"] == "PASS" and c.get("probe")
             and not any(re.search(r"\d", r) for r in c["probe"].get("require", []))]
    assert loose == []


def test_a_pass_probe_without_a_count_fails(tmp_path):
    con = _con(tmp_path, "Everything agrees")
    spec = dict(id="X", kind="PASS", expected="all agree", probe=dict(code_check="X-01", status="pass",
                                                                         require=["agrees"]))
    r = evaluate(con, "c", spec)
    assert r.result == FAIL and "pins no count" in r.got


def test_a_pass_probe_with_its_count_passes_and_a_wrong_count_fails(tmp_path):
    con = _con(tmp_path, "Quantity × rate = amount on all 150 priced abstract rows, zero errors (17 sheets)")
    spec = dict(id="X", kind="PASS", expected="150 rows", probe=dict(code_check="X-01", status="pass",
                                                                        require=["on all 150 priced", "zero errors"]))
    assert evaluate(con, "c", spec).result == PASS
    spec["probe"]["require"] = ["on all 128 priced", "zero errors"]
    assert evaluate(con, "c", spec).result == FAIL


def test_pinned_text_is_what_the_gate_shows(tmp_path):
    con = _con(tmp_path, "all 150 rows")
    spec = dict(id="X", kind="PASS", expected="128 rows", pinned="150 rows (recounted)",
                probe=dict(code_check="X-01", status="pass", require=["150 rows"]))
    assert evaluate(con, "c", spec).expected == "150 rows (recounted)"
