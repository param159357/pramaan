"""Day 3 acceptance (build plan §8).

Done when: 98 HIP blocks, 2,812 profile stations and the P-05/P-06 passing checks all
reproduce the Phase 0 numbers; the evidence viewer shows a rendered page with a highlight
at the stored bbox.

Uploads the Curve Report and both drawing sets through the HTTP app, then reads the model,
the observations and the evidence viewer. Skipped when samples/ is absent.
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
    "Curve Reports NH-753B.xlsx",
    "NH 753B - Plan & Profile.pdf",
    "Netrang Road Furniture Drawing.pdf",
]
PP, RF = "NH 753B - Plan & Profile.pdf", "Netrang Road Furniture Drawing.pdf"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    paths = [ROOT / "samples" / f for f in FILES]
    if not all(p.exists() for p in paths):
        pytest.skip("Day 3 sample documents not present")
    dbp = tmp_path_factory.mktemp("day3") / "pramaan.db"
    client = TestClient(create_app(dbp))
    r = client.post("/cases", data={"name": "NH-753B Day 3"}, follow_redirects=False)
    case_url = r.headers["location"]
    handles = [open(p, "rb") for p in paths]
    try:
        r = client.post(f"{case_url}/upload", files=[("files", (p.name, h)) for p, h in zip(paths, handles)],
                        follow_redirects=False)
    finally:
        for h in handles:
            h.close()
    assert r.status_code == 303, r.text[:500]
    con = db.connect(dbp)
    docs = {d["filename"]: d for d in con.execute("SELECT * FROM documents")}
    return client, case_url.rsplit("/", 1)[-1], con, docs


def obs(con, case_id, check_id, status):
    return con.execute("SELECT * FROM observations WHERE case_id=? AND check_id=? AND status=? ORDER BY title",
                       (case_id, check_id, status)).fetchall()


def test_drawings_loaded_as_vector_with_roles(env):
    _, case_id, con, docs = env
    assert all(d["status"] == "loaded" for d in docs.values())
    assert docs[PP]["role"] == "PLAN_PROFILE" and docs[RF]["role"] == "ROAD_FURNITURE"
    assert docs[FILES[0]]["role"] == "CURVE_REPORT"
    kinds = dict(con.execute("SELECT p.kind, COUNT(*) FROM pages p JOIN documents d ON d.doc_id=p.doc_id"
                             " WHERE d.case_id=? GROUP BY p.kind", (case_id,)).fetchall())
    assert kinds.get("scanned", 0) == 0                      # 141 drawing pages, every one vector
    assert sum(kinds.values()) == 83 + 58 and kinds["digital"] >= 138


def test_hip_blocks_98_and_97_distinct_with_bbox(env):
    _, case_id, con, docs = env
    n = {fn: con.execute("SELECT COUNT(DISTINCT record_id), SUM(bbox IS NULL) FROM assertions"
                         " WHERE doc_id=? AND entity_type='HIP'", (docs[fn]["doc_id"],)).fetchone()
         for fn in (PP, RF)}
    assert n[RF][0] == 98 and n[PP][0] == 97 and n[RF][1] == 0 and n[PP][1] == 0
    # 97 resolve to the same entity across the two sets (T1: same type, same chainage)
    shared = con.execute("SELECT COUNT(*) FROM (SELECT entity_key FROM assertions WHERE case_id=? AND"
                         " entity_type='HIP' GROUP BY entity_key HAVING COUNT(DISTINCT doc_id)=2)", (case_id,)).fetchone()[0]
    assert shared == 97


def test_profile_band_2812_stations_at_20m(env):
    _, case_id, con, docs = env
    chs = [r[0] for r in con.execute("SELECT DISTINCT ch_from_m FROM assertions WHERE doc_id=? AND"
                                     " entity_type='PROFILE_STATION' ORDER BY ch_from_m", (docs[PP]["doc_id"],))]
    assert len(chs) == 2812 and chs[0] == 116_680 and chs[-1] == 172_900
    assert {b - a for a, b in zip(chs, chs[1:])} == {20}
    # every station has its EGL readings and an FRL (one per carriageway on divided sections)
    full = con.execute(
        "SELECT COUNT(*) FROM (SELECT record_id, SUM(attribute IN ('frl_m','frl_lhs_m','frl_rhs_m')) f,"
        " SUM(attribute='egl_cl_m') e FROM assertions WHERE doc_id=? AND entity_type='PROFILE_STATION'"
        " GROUP BY record_id HAVING f > 0 AND e > 0)", (docs[PP]["doc_id"],)).fetchone()[0]
    assert full >= 2811
    t = con.execute("SELECT * FROM sheet_tables WHERE table_id=?", (f"{docs[PP]['doc_id']}:PROFILE",)).fetchone()
    notes = " ".join(json.loads(t["notes"]))
    assert "2812 stations from 58 sheets" in notes and "19 service-road profile sheets set aside" in notes


def test_p06_drawing_vs_drawing_97_of_97(env):
    _, case_id, con, _ = env
    passes = obs(con, case_id, "P-06", "pass")
    [x] = [o for o in passes if "shared HIP blocks" in o["title"]]
    assert x["title"] == "Plan & Profile and Road Furniture Drawing agree on 97 of 97 shared HIP blocks"
    assert x["datum"] == "DESIGN" and x["confidence_band"] == "HIGH"
    d = json.loads(x["detail"])
    fields = {f["field"]: (f["agree"], f["differ"]) for f in d["fields"]}
    assert all(fields[k] == (97, 0) for k in ("R", "Ls1", "V", "e%"))
    assert [s["hip"] for s in d["one_set_only"]] == ["124+242.28"]
    assert not obs(con, case_id, "P-06", "finding")       # repeats within each set agree too


def test_p05_drawing_vs_curve_report_72_of_72(env):
    _, case_id, con, _ = env
    [x] = obs(con, case_id, "P-05", "pass")
    assert "agree on R and V at 72 of 72 matched HIPs" in x["title"]
    d = json.loads(x["detail"])
    assert len(d["matched"]) == 72 and all(r["agree"] == "yes" for r in d["matched"])
    assert len(d["unmatched"]) == 26 and "all 26 carry transition spirals" in x["summary"]


def test_overlapping_profile_sheets_disagree_on_sheet_6_and_8(env):
    _, case_id, con, _ = env
    [x] = obs(con, case_id, "I-13", "finding")
    assert "24 level readings differ" in x["title"] and "p5/p6" in x["title"] and x["datum"] == "DESIGN"


def test_evidence_viewer_highlights_the_stored_bbox(env):
    client, case_id, con, docs = env
    a = con.execute("SELECT * FROM assertions WHERE doc_id=? AND attribute='radius_m' AND value_raw='8696.348 m'"
                    " ORDER BY page_no LIMIT 1", (docs[PP]["doc_id"],)).fetchone()
    # the finding page links each page-cited evidence row to the viewer
    [p06] = [o for o in obs(con, case_id, "P-06", "pass") if "shared HIP" in o["title"]]
    page = html.unescape(client.get(f"/cases/{case_id}/findings/{p06['obs_id']}").text)
    assert f"/cases/{case_id}/evidence?doc_id={docs[PP]['doc_id']}&page={a['page_no']}&bbox=" in page
    r = client.get(f"/cases/{case_id}/evidence", params=dict(doc_id=a["doc_id"], page=a["page_no"], bbox=a["bbox"],
                                                              value=a["value_raw"]))
    assert r.status_code == 200
    # the sheet is rotated 270°: the rotated-text bbox becomes a horizontal box on the rendered page
    m = re.search(r'class="hl" style="left:([\d.]+)%;top:([\d.]+)%;width:([\d.]+)%;height:([\d.]+)%', r.text)
    left, top, width, height = map(float, m.groups())
    assert width > height and 0 < left < 100 and 0 < top < 100
    assert "radius_m" in r.text and "rotated 270" in r.text
    img = client.get(f"/docs/{a['doc_id']}/page/{a['page_no']}.png?zoom=1")
    assert img.status_code == 200 and img.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert client.get(f"/docs/{a['doc_id']}/page/999.png").status_code == 404
