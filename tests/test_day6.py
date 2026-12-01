"""Day 6 without sample files: queue order, narration, the harness's comparison and injection."""
import json
import sqlite3

from app import db
from app.observe import narrate
from app.observe.observation import FINDING, Observation
from app.observe import priority as P
from app.observe.queue import verify_queue
from harness.mutate.catalogue import CATALOGUE, Cell, Mutation
from harness.mutate.run import compare
from harness.mutate import apply

COLS = ["obs_id", "case_id", "check_id", "family", "status", "title", "summary", "impact", "priority",
        "confidence", "confidence_band", "datum", "detail", "evidence"]


def _store(con, obs: list[Observation]):
    for o in obs:
        d = o.finalize()
        d["case_id"] = "c"
        con.execute(f"INSERT INTO observations({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                    tuple(d[c] for c in COLS))
    con.commit()


def _ev(conf):
    return dict(doc_id="d", doc="Doc", sheet="S", cell="A1", confidence=conf)


def test_queue_orders_by_priority_then_confidence_never_multiplied(tmp_path):
    dbp = tmp_path / "q.db"
    db.init_db(dbp)
    con = db.connect(dbp)
    _store(con, [
        Observation("X-1", "t", FINDING, "major sure", "s", impact=P.QUANTITY, base_priority=P.MAJOR, evidence=[_ev(1.0)]),
        Observation("X-2", "t", FINDING, "safety unsure", "s", impact=P.SAFETY_CRITICAL, evidence=[_ev(0.3)]),
        Observation("X-3", "t", FINDING, "critical sure", "s", impact=P.SAFETY_CRITICAL, evidence=[_ev(1.0)]),
        Observation("X-4", "t", FINDING, "major aligned", "s", impact=P.QUANTITY, base_priority=P.MAJOR,
                    method="alignment", evidence=[_ev(1.0)]),
    ])
    q = verify_queue(con, "c")
    assert [i["o"]["title"] for i in q] == ["safety unsure", "critical sure", "major aligned", "major sure"]
    first = q[0]
    assert first["o"]["priority"] == "CRITICAL" and first["verify_first"]          # 0.3 still CRITICAL
    assert "confidence 0.30" in first["reasons"][0]
    assert any("aligned across documents" in r for r in q[2]["reasons"]) and not q[2]["verify_first"]


def test_narration_is_presentation_only(monkeypatch):
    o = Observation("X-1", "t", FINDING, "A title", "s", impact=P.FINANCIAL, base_priority=P.MAJOR,
                    datum="DESIGN", evidence=[_ev(1.0)]).finalize()
    monkeypatch.setenv("PRAMAAN_NARRATION", "1")
    text = narrate.narrate(o)
    assert "reconcile this: A title" in text and "DESIGN chainage" in text and "not a determination of error" in text
    monkeypatch.setenv("PRAMAAN_NARRATION", "0")
    assert narrate.narrate(o) is None
    assert o == Observation("X-1", "t", FINDING, "A title", "s", impact=P.FINANCIAL, base_priority=P.MAJOR,
                            datum="DESIGN", evidence=[_ev(1.0)]).finalize()


def test_compare_detects_only_the_target_check():
    base = [dict(obs_id="a", check_id="P-15", status="pass", title="t", summary="s", detail="{}")]
    mut = [dict(obs_id="b", check_id="P-15", status="finding", title="t2", summary="s2", detail="{}"),
           dict(obs_id="c", check_id="R-13", status="finding", title="t3", summary="s3", detail="{}")]
    hit, titles, other, moved = compare(base, mut, "P-15")
    assert hit and titles == ["t2"] and other == ["R-13"] and moved == 3
    assert compare(base, base, "P-15") == (False, [], [], 0)


def test_catalogue_is_well_formed():
    ids = [m.id for m in CATALOGUE]
    assert len(ids) == len(set(ids)) and len(ids) >= 12
    assert {m.check for m in CATALOGUE} >= {"P-15", "R-13", "I-16", "I-01", "P-13", "P-01", "P-02", "P-03", "P-04"}


def test_logic_injection_rewrites_the_cell_and_renormalises(tmp_path):
    dbp = tmp_path / "i.db"
    db.init_db(dbp)
    con = db.connect(dbp)
    for aid, attr, raw in (("r1:F14:length_m", "length_m", "3260"), ("r1:F14:block", "block", "Subgrade")):
        con.execute("INSERT INTO assertions(assertion_id, case_id, doc_id, sheet, cell, attribute, value_raw, value_norm)"
                    " VALUES (?,?,?,?,?,?,?,?)", (aid, "c", "d", "Mes", "F14", attr, raw, raw))
    con.execute("INSERT INTO assertions(assertion_id, case_id, doc_id, sheet, cell, attribute, value_raw, value_norm)"
                " VALUES ('r2:B7:ch_from', 'c', 'd', 'TCS', 'B7', 'ch_from', '136100', '136100')")
    con.commit()
    n = apply.inject(con, "c", Mutation("T1", "R-13", "f", Cell("Mes", "F14"), 3260, 3200, "x"), "d", tmp_path)
    assert n == 1
    vals = dict(con.execute("SELECT attribute, value_norm FROM assertions WHERE cell='F14'").fetchall())
    assert vals == {"length_m": "3200", "block": "Subgrade"}           # the context assertion is untouched
    apply.inject(con, "c", Mutation("T2", "P-13", "f", Cell("TCS", "B7"), 136100, "136+150", "x"), "d", tmp_path)
    assert con.execute("SELECT value_norm FROM assertions WHERE cell='B7'").fetchone()[0] == "136150"
