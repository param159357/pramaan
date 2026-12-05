"""Day 2 acceptance (build plan §8).

Done when: R-01 (DEMO 2) and I-02 are on screen as real findings.

Uploads the cost estimate, the TCS Schedule, Schedules A–D and the PATSC deck through the
HTTP app in one request, then reads the findings pages. Skipped when samples/ is absent.
"""
from __future__ import annotations

import html
import json
import re

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import create_app
from tests.conftest import ROOT

FILES = [
    "Cost Estimate - Road works (R4) (15.09.2026).xlsx",
    "TCS Schedule NH-753B (02-09-2026).pdf",
    "Schedule A (NH-753B).pdf",
    "Schedule B (NH-753B).pdf",
    "Schedule C (NH-753B).pdf",
    "Schedule D (NH-753B).pdf",
    "PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx",
]


@pytest.fixture(scope="module")
def env(tmp_path_factory, sample_xlsx):
    paths = [ROOT / "samples" / f for f in FILES]
    if not all(p.exists() for p in paths):
        pytest.skip("Day 2 sample documents not present")
    dbp = tmp_path_factory.mktemp("day2") / "pramaan.db"
    client = TestClient(create_app(dbp))
    r = client.post("/cases", data={"name": "NH-753B Day 2"}, follow_redirects=False)
    case_url = r.headers["location"]
    handles = [open(p, "rb") for p in paths]
    try:
        r = client.post(f"{case_url}/upload", files=[("files", (p.name, h)) for p, h in zip(paths, handles)],
                        follow_redirects=False)
    finally:
        for h in handles:
            h.close()
    assert r.status_code == 303, r.text[:500]
    return client, case_url.rsplit("/", 1)[-1], db.connect(dbp)


def obs(con, case_id, check_id, status="finding", like="%"):
    return con.execute("SELECT * FROM observations WHERE case_id=? AND check_id=? AND status=? AND title LIKE ?"
                       " ORDER BY title", (case_id, check_id, status, like)).fetchall()


def page(client, url) -> str:
    r = client.get(url)
    assert r.status_code == 200, url
    return html.unescape(r.text)


# ---- ingest ---------------------------------------------------------------------

def test_all_documents_loaded_with_roles_and_no_scanned_pages(env):
    _, case_id, con = env
    docs = {r["filename"]: r for r in con.execute("SELECT * FROM documents WHERE case_id=?", (case_id,))}
    assert len(docs) == 7 and all(d["status"] == "loaded" for d in docs.values())
    assert docs["TCS Schedule NH-753B (02-09-2026).pdf"]["role"] == "TCS_SCHEDULE"
    assert docs["Schedule B (NH-753B).pdf"]["role"] == "SCHEDULE_B"
    assert docs["PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx"]["role"] == "PATSC"
    kinds = dict(con.execute("SELECT p.kind, COUNT(*) FROM pages p JOIN documents d ON d.doc_id=p.doc_id"
                             " WHERE d.case_id=? GROUP BY p.kind", (case_id,)).fetchall())
    assert kinds.get("scanned", 0) == 0
    assert kinds["digital"] == 5 + 19 + 61 + 24 + 12


def test_both_tcs_pdfs_yield_126_segments_with_page_provenance(env):
    _, case_id, con = env
    for fn in ("TCS Schedule%", "Schedule B%"):
        n, pages, nobbox = con.execute(
            "SELECT COUNT(DISTINCT a.record_id), COUNT(DISTINCT a.page_no), SUM(a.bbox IS NULL) FROM assertions a"
            " JOIN documents d ON d.doc_id=a.doc_id WHERE d.case_id=? AND d.filename LIKE ?"
            " AND a.entity_type='TCS_SEGMENT'", (case_id, fn)).fetchone()
        assert n == 126 and pages >= 5 and nobbox == 0


# ---- Done when: R-01 on screen ---------------------------------------------------

def test_r01_is_a_critical_finding_with_the_phase0_numbers(env):
    _, case_id, con = env
    [o] = obs(con, case_id, "R-01")
    assert o["priority"] == "CRITICAL" and o["datum"] == "DESIGN" and o["confidence_band"] == "HIGH"
    assert "0 of 127 boundary points" in o["title"] and "62%" in o["title"]
    assert "agree on 126 of 126 intervals with zero differences" in o["summary"]
    d = json.loads(o["detail"])
    src = {s["source"].split(" · ")[0]: s for s in d["sources"]}
    assert (src["Cost Estimate"]["segments"], src["Cost Estimate"]["codes"]) == (53, 8)
    assert (src["Schedule B"]["segments"], src["Schedule B"]["codes"], src["Schedule B"]["coverage"]) == (126, 19, "100%")
    assert src["TCS Schedule"]["covered_m"] == 56_230
    sample = {r["chainage"]: r for r in d["sample"]}
    # PHASE0_AUDIT F-01: same ground, different cross-section
    assert sample["136+100"]["Cost Estimate · TCS Schedule"] == "TCS-1"
    assert sample["136+100"]["Schedule B · p14:T2"].startswith("TCS-4 (135+320–136+300)")
    assert sample["138+100"]["Cost Estimate · TCS Schedule"] == "Retained"
    assert sample["140+430"]["TCS Schedule · p1:T1"].startswith("TCS-8B")
    assert sample["141+380"]["Schedule B · p14:T2"].startswith("TCS-5")


def test_r01_on_screen(env):
    client, case_id, con = env
    listing = page(client, f"/cases/{case_id}/findings")
    [o] = obs(con, case_id, "R-01")
    assert o["title"] in re.sub(r"<[^>]+>", "", listing) and "CRITICAL" in listing
    detail = page(client, f"/cases/{case_id}/findings/{o['obs_id']}")
    for text in ("0 of 127", "127 of 127", "62%", "136+100", "TCS-4 (135+320–136+300)", "DESIGN",
                 "TCS Schedule!B7", "p.2"):
        assert text in detail, text


# ---- Done when: I-02 on screen ---------------------------------------------------

def test_i02_total_project_cost_formula(env):
    _, case_id, con = env
    recap = obs(con, case_id, "I-02", like="Printed formula (B+C+D+E) gives%RECAP (HAM)")
    patsc = obs(con, case_id, "I-02", like="Printed formula (B+C+D+E) gives%PATSC%")
    assert len(recap) == 1 and len(patsc) == 1
    assert "Rs 2,244.20 Cr, stated Rs 1,252.58 Cr" in recap[0]["title"]
    assert "Rs 1,252.58 Cr" in patsc[0]["title"]
    assert "reproduced by C at row 35 + D at row 40 + E at row 44 (omitting B)" in recap[0]["summary"]
    assert "PATSC presentation" in recap[0]["summary"]   # the label propagated to the approval deck
    assert recap[0]["priority"] == "MAJOR"


def test_i02_on_screen(env):
    client, case_id, con = env
    [o] = obs(con, case_id, "I-02", like="Printed formula (B+C+D+E) gives%RECAP (HAM)")
    assert o["title"] in re.sub(r"<[^>]+>", "", page(client, f"/cases/{case_id}/findings"))
    detail = page(client, f"/cases/{case_id}/findings/{o['obs_id']}")
    for text in ("Total Project Cost (B+C+D+E):", "Rs 2,244.20 Cr", "Rs 1,252.58 Cr", "RECAP (HAM)!C45",
                 "Total Estimated Civil Construction Cost with GST"):
        assert text in detail, text


# ---- the rest of the answer sheet that Day 2 data can reach ------------------------

def test_passing_checks(env):
    _, case_id, con = env
    [p07] = obs(con, case_id, "P-07", "pass")
    assert "agree on 126 of 126 TCS intervals" in p07["title"]
    [p08] = obs(con, case_id, "P-08", "pass")
    assert "RECAP (HAM)" in p08["title"] and "PATSC" in p08["title"]
    assert json.loads(p08["detail"])["rows"].__len__() >= 35          # 17 items, sub-totals, total
    assert len(obs(con, case_id, "P-13", "pass")) == 3                # every segmentation internally clean


def test_answer_sheet_findings(env):
    _, case_id, con = env
    titles = [o["title"] for o in con.execute(
        "SELECT title FROM observations WHERE case_id=? AND status='finding'", (case_id,))]
    def has(pattern):
        return any(re.search(pattern, t) for t in titles)
    assert has(r"24,760 ≠ Σ of 14 rows 24,756 .*Schedule D")          # I-08
    assert has(r"4,051 ≠ Σ of 69 rows 4,050 .*Schedule C")            # I-08
    assert has(r"\(B\+C\+D\+E\) names a section that does not exist .*RECAP \(EPC\)")  # F-12
    assert has(r"identifiers used twice: .*\(B\).*\(C\).*\(D\) .*RECAP \(HAM\)")        # I-11
    assert has(r"Residual template text: chainage range outside the project .*PATSC presentation slide 1")  # F-31
    assert has(r"Residual template text: unfilled placeholder .*Schedule B")                 # F-33
    assert has(r"serial 6 absent .*Schedule B")


def test_extraction_gaps_are_not_findings(env):
    _, case_id, con = env
    [u] = obs(con, case_id, "A-02", "unevaluable", "%Schedule C · p7:T1%")
    assert "missed by the table reader" in u["title"]
    assert not obs(con, case_id, "A-02", "finding", "%Bridge%")   # the unlabelled sub-total is recognised


def test_every_finding_has_provenance_and_datum_where_it_cites_chainage(env):
    _, case_id, con = env
    for o in con.execute("SELECT * FROM observations WHERE case_id=? AND status='finding'", (case_id,)):
        ev = json.loads(o["evidence"])
        assert ev, o["title"]
        for e in ev:
            assert (e.get("sheet") and e.get("cell")) or e.get("page_no"), (o["title"], e)
        if o["check_id"] in ("R-01", "P-13", "A-01"):
            assert o["datum"] in ("DESIGN", "EXISTING")


def test_rendered_pages_never_say_loss(env):
    client, case_id, con = env
    urls = [f"/cases/{case_id}", f"/cases/{case_id}/findings?status=all"] + [
        f"/cases/{case_id}/findings/{o['obs_id']}" for o in con.execute(
            "SELECT obs_id FROM observations WHERE case_id=? AND status='finding'", (case_id,))]
    for u in urls:
        assert not re.search(r"\blos(s|ses)\b", page(client, u), re.I), u


def test_report(env, capsys):
    """Prints the Day 2 summary when run with -s."""
    _, case_id, con = env
    with capsys.disabled():
        print("\n\n=== PRAMAAN Day 2 acceptance summary ===")
        for d in con.execute("SELECT d.filename, d.role_label, (SELECT COUNT(*) FROM pages p WHERE p.doc_id=d.doc_id) pg,"
                             " (SELECT COUNT(*) FROM sheet_tables t WHERE t.doc_id=d.doc_id) tb,"
                             " (SELECT COUNT(DISTINCT record_id) FROM records r WHERE r.doc_id=d.doc_id) rc"
                             " FROM documents d WHERE d.case_id=? ORDER BY d.uploaded_at", (case_id,)):
            print(f"  {d['role_label']:22} pages {d['pg'] or '-':>3}  tables {d['tb']:>3}  records {d['rc']:>5}")
        counts = dict(con.execute("SELECT status, COUNT(*) FROM observations WHERE case_id=? GROUP BY status",
                                  (case_id,)).fetchall())
        print(f"observations: {counts}")
        print("findings (priority · confidence · check · title):")
        for o in con.execute("SELECT * FROM observations WHERE case_id=? AND status='finding' ORDER BY "
                             "CASE priority WHEN 'CRITICAL' THEN 0 WHEN 'MAJOR' THEN 1 ELSE 2 END, check_id, title",
                             (case_id,)):
            print(f"  {o['priority']:8} {o['confidence_band']:6} {o['check_id']:6} {o['title'][:130]}")
        print("passing checks:")
        for o in con.execute("SELECT * FROM observations WHERE case_id=? AND status='pass' AND check_id IN"
                             " ('P-07','P-08','P-13') ORDER BY check_id", (case_id,)):
            print(f"  {o['check_id']:6} {o['title'][:130]}")
