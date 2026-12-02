"""Day 6 acceptance (build plan §8): metrics, ribbon, verify-first queue, coverage, exports.

Done when docs/METRICS.md is generated from a real run with both recall tables and a one-command
reproduction (`python -m harness.mutate.run`). These tests run the harness's logic suite on the
Day 5 case, check the pages and exports, and prove determinism and narration-off equivalence.
Skipped when samples/ is absent.
"""
from __future__ import annotations

import html
import io
import json
import re
import sqlite3

import pymupdf
import pytest
from openpyxl import load_workbook

from app import config, db
from app.model import store
from app.validate.run import run_all
from harness.mutate.catalogue import CATALOGUE
from harness.mutate.run import from_case, run_logic
from tests.conftest import ROOT

LOSS = re.compile(r"\blos(s|ses)\b", re.I)


@pytest.fixture(scope="module")
def env(cost_case):
    return cost_case


def _db_path(con) -> str:
    return con.execute("PRAGMA database_list").fetchone()["file"]


def test_logic_suite_detects_every_cost_estimate_mutation(env, tmp_path):
    _, case_id, con = env
    base = from_case(_db_path(con), case_id)
    for m in [m for m in CATALOGUE if m.file.startswith("Cost Estimate")]:
        r = run_logic(base, m, tmp_path)
        assert r.error is None and r.injected, (m.id, r.error)
        assert r.detected, (m.id, m.check)


def test_queue_page_lists_every_finding_in_priority_order(env):
    client, case_id, con = env
    page = html.unescape(client.get(f"/cases/{case_id}/queue").text)
    n = con.execute("SELECT COUNT(*) FROM observations WHERE case_id=? AND status='finding'", (case_id,)).fetchone()[0]
    assert page.count('class="pri ') == n
    order = re.findall(r'class="pri (critical|major|minor)"', page)
    rank = {"critical": 0, "major": 1, "minor": 2}
    assert [rank[p] for p in order] == sorted(rank[p] for p in order)
    assert "Two unreconciled earthwork totals" in page and not LOSS.search(page)


def test_coverage_page(env):
    client, case_id, _ = env
    page = html.unescape(client.get(f"/cases/{case_id}/coverage").text)
    assert "page with no text layer" in page and "no OCR anywhere in the stack" in page
    unloaded = page.split("Sheets profiled, not loaded")[1]
    assert "Mes-MCW(RE)" not in unloaded  # loaded, so not listed as unloaded
    assert "Cost Estimate - Road works (R4) (15.09.2026).xlsx" in page


def test_ribbon_places_findings_on_chainage(env):
    client, case_id, _ = env
    page = html.unescape(client.get(f"/cases/{case_id}/ribbon").text)
    assert '<svg class="ribbon"' in page and "TCS Schedule · p1:T1" in page
    assert "Findings · critical" in page and 'class="fd critical"' in page


def test_exports(env):
    client, case_id, con = env
    x = client.get(f"/cases/{case_id}/export.xlsx")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Case", "Findings", "Passing checks", "Not evaluable", "Looked at, not reported",
                             "Evidence", "Coverage"]
    n = con.execute("SELECT COUNT(*) FROM observations WHERE case_id=? AND status='finding'", (case_id,)).fetchone()[0]
    assert wb["Findings"].max_row == n + 1
    p = client.get(f"/cases/{case_id}/export.pdf")
    assert p.headers["content-type"] == "application/pdf"
    with pymupdf.open(stream=p.content, filetype="pdf") as doc:
        text = "".join(pg.get_text() for pg in doc).replace("ﬁ", "fi").replace("ﬂ", "fl")  # ligatures
    assert "verify-first order" in text and "Rs 6.23 Cr" in text and not LOSS.search(text)


def test_determinism_rerun_is_byte_identical(env, tmp_path):
    _, case_id, con = env
    dst = sqlite3.connect(tmp_path / "copy.db")
    sqlite3.connect(_db_path(con)).backup(dst)
    dst.close()
    c = db.connect(tmp_path / "copy.db")
    before = [tuple(r) for r in c.execute("SELECT * FROM observations WHERE case_id=? ORDER BY obs_id", (case_id,))]
    for _ in range(2):
        run_all(c, case_id)
        after = [tuple(r) for r in c.execute("SELECT * FROM observations WHERE case_id=? ORDER BY obs_id", (case_id,))]
        assert after == before


def _normalised(dbp, case_id):
    c = db.connect(dbp)
    names = {d["doc_id"]: d["filename"] for d in c.execute("SELECT doc_id, filename FROM documents")}
    out = []
    for o in c.execute("SELECT * FROM observations WHERE case_id=?", (case_id,)):
        row = {k: o[k] for k in o.keys() if k not in ("obs_id", "case_id")}
        for doc_id, fn in names.items():
            row = {k: v.replace(doc_id, fn) if isinstance(v, str) else v for k, v in row.items()}
        out.append(json.dumps(row, sort_keys=True))
    return sorted(out)


def test_determinism_two_independent_uploads_agree(tmp_path):
    src = ROOT / "samples" / "Curve Reports NH-753B.xlsx"
    if not src.exists():
        pytest.skip("Curve Report not present")
    results = []
    for k in ("a", "b"):
        dbp = tmp_path / f"{k}.db"
        db.init_db(dbp)
        c = db.connect(dbp)
        cid = store.create_case(c, f"run {k}")
        did = store.add_document(c, cid, src, src.name)
        store.ingest_document(c, cid, did, validate=True)
        results.append(_normalised(dbp, cid))
    assert results[0] == results[1] and len(results[0]) > 5


def test_narration_off_changes_no_observation(env, tmp_path, monkeypatch):
    client, case_id, con = env
    rows = {}
    for flag in ("1", "0"):
        monkeypatch.setenv("PRAMAAN_NARRATION", flag)
        dst = sqlite3.connect(tmp_path / f"n{flag}.db")
        sqlite3.connect(_db_path(con)).backup(dst)
        dst.close()
        c = db.connect(tmp_path / f"n{flag}.db")
        run_all(c, case_id)
        rows[flag] = [tuple(r) for r in c.execute("SELECT * FROM observations WHERE case_id=? ORDER BY obs_id",
                                                  (case_id,))]
    assert rows["1"] == rows["0"]
    o = con.execute("SELECT obs_id FROM observations WHERE case_id=? AND check_id='I-01'", (case_id,)).fetchone()
    monkeypatch.setenv("PRAMAAN_NARRATION", "1")
    on = html.unescape(client.get(f"/cases/{case_id}/findings/{o['obs_id']}").text)
    monkeypatch.setenv("PRAMAAN_NARRATION", "0")
    off = html.unescape(client.get(f"/cases/{case_id}/findings/{o['obs_id']}").text)
    assert "PRAMAAN asks the consultant to reconcile this" in on and "PRAMAAN asks" not in off
    strip = lambda s: re.sub(r'<p class="note small">.*?</p>', "", s, flags=re.S)
    assert strip(on) == strip(off)


def test_metrics_document_has_both_tables_and_reproduction():
    p = config.ROOT / "docs" / "METRICS.md"
    if not p.exists():
        pytest.skip("docs/METRICS.md not generated yet: python -m harness.mutate.run")
    t = p.read_text(encoding="utf-8")
    assert "| E2E (from the file) |" in t and "| Logic-only (from the assertions) |" in t
    assert "python -m harness.mutate.run" in t and "## Null controls" in t and "## Determinism" in t
    assert not LOSS.search(t)
