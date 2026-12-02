"""The seven screens without sample files: a synthetic case with one Excel-cited finding and one pass."""
import io
import json

import pytest
from openpyxl import Workbook, load_workbook
from starlette.testclient import TestClient

from app import db
from app.main import create_app
from app.model import store


@pytest.fixture
def env(tmp_path):
    app = create_app(tmp_path / "p.db")
    client = TestClient(app)
    con = db.connect(tmp_path / "p.db")
    cid = store.create_case(con, "UI case", case_id="UI")
    wb = Workbook()
    ws = wb.active
    ws.title = "TCS Schedule"
    ws.append(["Sr", "From", "To", "Length", "TCS"])
    for i in range(1, 15):
        ws.append([i, 136000 + 100 * i, 136100 + 100 * i, 100, f"TCS-{i % 3 + 1}"])
    ws["D16"] = "=SUM(D2:D15)"
    x = tmp_path / "ce.xlsx"
    wb.save(x)
    con.execute("INSERT INTO documents(doc_id, case_id, filename, path, kind, role_label, status) VALUES"
                " ('dx', ?, 'ce.xlsx', ?, 'xlsx', 'Cost Estimate', 'loaded')", (cid, str(x)))
    rows = [
        ("F1", "R-01", "reconciliation", "finding", "Cost estimate shares 0 of 3 boundaries", "CRITICAL", "CRITICAL",
         [dict(doc_id="dx", doc="Cost Estimate", sheet="TCS Schedule", cell="B7", value="136600", confidence=1.0)]),
        ("F2", "A-02", "internal", "finding", "Stated total differs", "MINOR", "MINOR", []),
        ("P1", "P-05", "reconciliation", "pass", "Drawings and Curve Report agree on R and V at 72 of 72 matched HIPs",
         None, "INFO", []),
    ]
    for oid, chk, fam, st, title, sev, pri, ev in rows:
        con.execute("INSERT INTO observations(obs_id, case_id, check_id, family, status, title, summary, impact,"
                    " priority, confidence, confidence_band, detail, evidence, severity, code_clause, suggested_action)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, cid, chk, fam, st, title, "summary", "QUANTITY", pri, 1.0, "HIGH", "{}", json.dumps(ev), sev,
                     "IRC:SP:84 §2" if oid == "F1" else None, "Ask the consultant." if st == "finding" else None))
    con.commit()
    return client, cid, con


def test_every_screen_renders(env):
    client, cid, _ = env
    for path in ["/", f"/cases/{cid}/progress", f"/cases/{cid}/coverage", f"/cases/{cid}/self-check",
                 f"/cases/{cid}/findings", f"/cases/{cid}/export", f"/cases/{cid}/ribbon", f"/cases/{cid}/profile",
                 f"/cases/{cid}/superelevation"]:
        assert client.get(path).status_code == 200, path


def test_evidence_viewer_shows_the_excel_cell_in_its_grid(env):
    client, cid, _ = env
    page = client.get(f"/cases/{cid}/findings/F1").text
    assert 'class="sev CRITICAL"' in page and "IRC:SP:84 §2" in page and "Ask the consultant." in page
    assert "HIGH 1.00" in page                              # confidence shown apart from severity
    hit = page.split('class="n hit"')[1].split("</td>")[0]
    assert "136600" in hit                                  # B7, the cited cell, highlighted
    assert "Accept" in page and "Reject" in page and "Ask consultant" in page
    sheet = client.get(f"/cases/{cid}/evidence", params=dict(doc_id="dx", sheet="TCS Schedule", cell="D16")).text
    assert "=SUM(D2:D15)" in sheet                         # the formula bar carries the cell's own formula


def test_review_decision_is_stored_listed_and_exported(env):
    client, cid, con = env
    r = client.post(f"/cases/{cid}/findings/F1/review", data=dict(decision="ask", note="Which segmentation governs?"))
    assert r.status_code == 200 and 'class="ask on"' in r.text
    assert con.execute("SELECT decision, note FROM reviews WHERE obs_id='F1'").fetchone()[:] == \
        ("ask", "Which segmentation governs?")
    assert "Asked consultant" in client.get(f"/cases/{cid}/findings").text
    wb = load_workbook(io.BytesIO(client.get(f"/cases/{cid}/export.xlsx").content))
    head = [c.value for c in wb["Findings"][1]]
    for col in ("Severity", "Code clause", "Suggested action", "Decision"):
        assert col in head
    row = {h: c.value for h, c in zip(head, wb["Findings"][2])}
    assert row["Severity"] == "CRITICAL" and row["Decision"] == "Asked consultant"
    assert client.post(f"/cases/{cid}/findings/F1/review", data=dict(decision="clear")).status_code == 200
    assert con.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
    assert client.post(f"/cases/{cid}/findings/F1/review", data=dict(decision="approve")).status_code == 400


def test_findings_filters_and_order(env):
    client, cid, _ = env
    page = client.get(f"/cases/{cid}/findings").text
    assert page.index("Cost estimate shares") < page.index("Stated total differs")   # CRITICAL before MINOR
    only_minor = client.get(f"/cases/{cid}/findings", params={"sev": "MINOR"}).text
    rows = only_minor.split('id="rows"')[1]
    assert "Stated total differs" in rows and "Cost estimate shares" not in rows
    assert "Cost estimate shares" not in client.get(f"/cases/{cid}/findings", params={"fam": "internal"}).text \
        .split('id="rows"')[1]


def test_self_check_lists_the_pass_with_its_count(env):
    client, cid, _ = env
    page = client.get(f"/cases/{cid}/self-check").text
    assert "P-05" in page and "72/72" in page and "Drawing HIP vs Curve Report" in page


def test_unchecking_every_severity_shows_no_finding(env):
    client, cid, _ = env
    rows = client.get(f"/cases/{cid}/findings", params={"sev": ""}).text.split('id="rows"')[1]
    assert "No finding matches" in rows and "Stated total differs" not in rows


def test_slide_citation_marks_the_row_not_the_first_digit(env):
    client, cid, con = env
    con.execute("INSERT INTO documents(doc_id, case_id, filename, path, kind, role_label, status) VALUES"
                " ('ds', ?, 'p.pptx', 'p.pptx', 'pptx', 'PATSC presentation', 'loaded')", (cid,))
    con.execute("INSERT INTO pages(doc_id, page_no, kind, text) VALUES ('ds', 15, 'digital', ?)",
                ("1 | Length | Total Length = 56.230 km\n5 | Minor Bridges | Total = 26 Nos.",))
    ev = [dict(doc_id="ds", doc="PATSC presentation", page_no=15, value="5", confidence=1.0)]
    con.execute("UPDATE observations SET evidence=? WHERE obs_id='F2'", (json.dumps(ev),))
    con.commit()
    page = client.get(f"/cases/{cid}/findings/F2").text
    assert "<mark>5</mark> | Minor Bridges" in page and "<mark>5</mark>6.230" not in page
