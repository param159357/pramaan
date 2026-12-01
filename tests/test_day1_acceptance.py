"""Day 1 acceptance (build plan §8).

Done when: the model explorer lists entities by chainage and shows every assertion with
its sheet and cell.
Kill: if entity resolution precision is below ~90% on a 30-entity hand check, drop to
T1+T2 only.

Runs the real R4 workbook end to end through the HTTP app: upload → profile → load →
resolve → case view → explorer → entity pages. Skipped when samples/ is absent.
"""
from __future__ import annotations

import html
import re

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.cli import run_handcheck
from app.main import create_app
from app.model.normalise import format_chainage

ROW_RE = re.compile(r'<td class="num mono">([0-9]+\+[0-9]{3})?</td>')
KEY_RE = re.compile(r'entity\?key=([^"]+)"')


@pytest.fixture(scope="module")
def env(tmp_path_factory, sample_xlsx):
    dbp = tmp_path_factory.mktemp("day1") / "pramaan.db"
    client = TestClient(create_app(dbp))
    r = client.post("/cases", data={"name": "NH-753B Day 1"}, follow_redirects=False)
    assert r.status_code == 303
    case_url = r.headers["location"]
    case_id = case_url.rsplit("/", 1)[-1]
    with open(sample_xlsx, "rb") as f:
        r = client.post(f"{case_url}/upload", files={"file": (sample_xlsx.name, f)}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return client, case_id, db.connect(dbp)


def q1(con, sql, *args):
    return con.execute(sql, args).fetchone()[0]


# ---- Done when: explorer lists entities by chainage ---------------------------

def test_case_view_shows_profiled_workbook(env):
    client, case_id, con = env
    r = client.get(f"/cases/{case_id}")
    assert r.status_code == 200
    assert q1(con, "SELECT COUNT(*) FROM sheets") == 74
    assert q1(con, "SELECT status FROM documents") == "loaded"
    loaded = {row[0] for row in con.execute("SELECT sheet FROM sheets WHERE loaded=1")}
    assert {"TCS Schedule", "MCW VOL", "RA", "RECAP (HAM)", "Culvert", "CD Works", "Minor Bridge",
            "Major Bridge", "Grade Separator", "Grade Seperator", "Bridge"} <= loaded


def test_explorer_lists_entities_in_chainage_order(env):
    client, case_id, con = env
    n_ch = q1(con, "SELECT COUNT(*) FROM entities WHERE case_id=? AND ch_from_m IS NOT NULL", case_id)
    pages = -(-n_ch // 100)
    seen: list[int] = []
    for page in (1, 2, pages // 2, pages):
        r = client.get(f"/cases/{case_id}/explorer", params={"chainage_only": 1, "page": page})
        assert r.status_code == 200
        froms = [m for m in re.findall(r'<tr>\s*<td class="num mono">([0-9]+\+[0-9]{3})</td>', r.text)]
        assert len(froms) == 100 or page == pages
        metres = [int(a) * 1000 + int(b) for a, b in (f.split("+") for f in froms)]
        assert metres == sorted(metres), f"page {page} not in chainage order"
        seen.extend(metres)
    assert seen[0] == q1(con, "SELECT MIN(ch_from_m) FROM entities WHERE case_id=?", case_id)


def test_explorer_filters_by_type(env):
    client, case_id, _ = env
    r = client.get(f"/cases/{case_id}/explorer", params={"type": "TCS_SEGMENT"})
    assert "53 entities" in r.text
    assert "136+100" in r.text and "170+823" in r.text


# ---- Done when: every assertion with its sheet and cell -----------------------

def test_every_assertion_has_sheet_cell_and_entity(env):
    _, case_id, con = env
    total = q1(con, "SELECT COUNT(*) FROM assertions WHERE case_id=?", case_id)
    assert total > 40_000
    assert q1(con, "SELECT COUNT(*) FROM assertions WHERE case_id=? AND (sheet IS NULL OR cell IS NULL"
                   " OR cell NOT GLOB '[A-Z]*[0-9]')", case_id) == 0
    assert q1(con, "SELECT COUNT(*) FROM assertions a WHERE case_id=? AND NOT EXISTS"
                   " (SELECT 1 FROM entities e WHERE e.case_id=a.case_id AND e.entity_key=a.entity_key)",
              case_id) == 0


def test_no_chainage_without_its_datum(env):
    _, case_id, con = env
    assert q1(con, "SELECT COUNT(*) FROM assertions WHERE case_id=? AND ch_from_m IS NOT NULL AND datum IS NULL",
              case_id) == 0
    assert q1(con, "SELECT COUNT(*) FROM assertions WHERE case_id=? AND attribute IN"
                   " ('design_chainage','existing_chainage','ch_from','ch_to') AND datum IS NULL", case_id) == 0
    assert q1(con, "SELECT COUNT(*) FROM assertions WHERE case_id=? AND attribute='existing_chainage'"
                   " AND datum != 'EXISTING'", case_id) == 0


@pytest.mark.parametrize("where", [
    "entity_type='TCS_SEGMENT' AND ch_from_m=136100",
    "entity_type='VUP' AND ch_from_m=130250",
    "entity_type='RATE_ITEM' AND local_id='3.16'",
    "entity_type='EARTHWORK_STATION' AND ch_from_m=116680",
    "entity_type='SHEET_TOTAL' AND local_id='MCW VOL/Total Cut'",
    "entity_type='BOX_CULVERT' AND n_records=2",
    "entity_type='MINOR_BRIDGE' AND in_extent=0",
])
def test_entity_page_shows_every_assertion_with_sheet_and_cell(env, where):
    client, case_id, con = env
    key = q1(con, f"SELECT entity_key FROM entities WHERE case_id=? AND {where} ORDER BY entity_key LIMIT 1", case_id)
    r = client.get(f"/cases/{case_id}/entity", params={"key": key})
    assert r.status_code == 200
    page = html.unescape(r.text)
    rows = con.execute("SELECT sheet, cell FROM assertions WHERE case_id=? AND entity_key=?", (case_id, key)).fetchall()
    assert rows
    cells_on_page = set(re.findall(r'<td>([^<]+)</td><td class="mono">([A-Z]{1,3}[0-9]+)</td>', page))
    assert {(s, c) for s, c in rows} <= cells_on_page


# ---- the model holds what Phase 0 found ----------------------------------------

def test_tcs_schedule_sheet_matches_phase0(env):
    _, case_id, con = env
    n, lo, hi = con.execute("SELECT COUNT(*), MIN(ch_from_m), MAX(ch_to_m) FROM entities"
                            " WHERE case_id=? AND entity_type='TCS_SEGMENT'", (case_id,)).fetchone()
    assert (n, lo, hi) == (53, 136_100, 170_823)
    total = q1(con, "SELECT SUM(CAST(value_norm AS REAL)) FROM assertions WHERE case_id=?"
                    " AND entity_type='TCS_SEGMENT' AND attribute='length_m'", case_id)
    assert total == 34_723
    codes = {r[0] for r in con.execute("SELECT DISTINCT value_norm FROM assertions WHERE case_id=?"
                                       " AND entity_type='TCS_SEGMENT' AND attribute='tcs_code'", (case_id,))}
    assert len(codes) == 8 and "Retained" in codes


def test_mcw_vol_stations_and_duplicate_totals(env):
    _, case_id, con = env
    assert q1(con, "SELECT COUNT(*) FROM entities WHERE case_id=? AND entity_type='EARTHWORK_STATION'", case_id) == 5_622
    cut = con.execute("SELECT cell, CAST(value_norm AS REAL) FROM assertions WHERE case_id=? AND sheet='MCW VOL'"
                      " AND entity_key LIKE '%Total_Cut' AND attribute='value' ORDER BY cell", (case_id,)).fetchall()
    assert [(c, round(v, 1)) for c, v in cut] == [("M3", 1_252_034.5), ("M6", 961_840.6)]


def test_ra_rates_are_loaded(env):
    _, case_id, con = env
    rates = {r[0]: float(r[1]) for r in con.execute(
        "SELECT a2.value_norm, a.value_norm FROM assertions a JOIN assertions a2 ON a2.record_id=a.record_id"
        " WHERE a.case_id=? AND a.sheet='RA' AND a.attribute='rate' AND a2.attribute='item'", (case_id,))}
    assert rates["EMBANKMENT_BORROW"] == 148.77
    assert 42.48 in rates.values()  # excavation, used for the I-01 exposure on Day 5


def test_recap_duplicate_identifiers_stay_distinct(env):
    _, case_id, con = env
    for ident in ("(B)", "(C)", "(D)"):
        n = q1(con, "SELECT COUNT(DISTINCT entity_key) FROM assertions WHERE case_id=? AND sheet='RECAP (HAM)'"
                    " AND attribute='sr_no' AND value_norm=?", case_id, ident)
        assert n == 2, ident
    tpc = q1(con, "SELECT value_norm FROM assertions WHERE case_id=? AND sheet='RECAP (HAM)' AND cell='D45'", case_id)
    assert round(float(tpc), 2) == 1252.58


def test_out_of_extent_chainages_are_recorded_not_corrected(env):
    _, case_id, con = env
    raw = q1(con, "SELECT value_raw FROM assertions WHERE case_id=? AND sheet='Major Bridge'"
                  " AND attribute='design_chainage' AND value_raw LIKE '%+%'", case_id)
    assert raw == "70+058"
    assert q1(con, "SELECT COUNT(*) FROM entities WHERE case_id=? AND in_extent=0", case_id) > 0
    assert q1(con, "SELECT COUNT(*) FROM entities WHERE case_id=? AND in_extent=1"
                   " AND (ch_from_m < 116670 OR ch_from_m > 172900)", case_id) == 0


def test_datum_map_seeded_with_four_anchors(env):
    _, case_id, con = env
    rows = con.execute("SELECT kind, from_datum, to_datum, anchor_from, anchor_to FROM datum_map WHERE case_id=?"
                       " ORDER BY kind, anchor_from", (case_id,)).fetchall()
    assert [tuple(r) for r in rows] == [
        ("anchor", "EXISTING", "DESIGN", 118_745, 116_670),
        ("anchor", "EXISTING", "DESIGN", 175_100, 172_900),
        ("sum_invariant", "DESIGN", "DESIGN_REVERSE", 86_758, 86_758),
        ("sum_invariant", "EXISTING", "EXISTING_REVERSE", 90_000, 90_000),
    ]


# ---- Kill criterion ------------------------------------------------------------

def test_resolution_handcheck_precision(sample_xlsx):
    results = run_handcheck(str(sample_xlsx), str(config.ROOT / "tests" / "fixtures" / "resolution_handcheck.csv"))
    active = "+".join(config.RESOLUTION_TIERS)
    r = results[active]
    assert r["n_items"] == 30
    assert r["accuracy"] >= 0.90, f"{active}: {r['accuracy']:.0%} — kill criterion"
    assert r["merge_precision"] == 1.0
    # and the measurement that justified dropping T3/T4 still holds
    assert results["T1-T4"]["accuracy"] < 0.90


def test_report(env, sample_xlsx, capsys):
    """Not an assertion — prints the Day 1 summary when run with -s."""
    _, case_id, con = env
    results = run_handcheck(str(sample_xlsx), str(config.ROOT / "tests" / "fixtures" / "resolution_handcheck.csv"))
    with capsys.disabled():
        print("\n\n=== PRAMAAN Day 1 acceptance summary ===")
        print(f"sheets profiled      {q1(con, 'SELECT COUNT(*) FROM sheets')}"
              f"   tables found {q1(con, 'SELECT COUNT(*) FROM sheet_tables')}"
              f"   quarantined {q1(con, chr(39).join(['SELECT COUNT(*) FROM sheet_tables WHERE status=', 'quarantined', '']))}")
        print(f"sheets loaded        {q1(con, 'SELECT COUNT(*) FROM sheets WHERE loaded=1')}")
        print(f"assertions           {q1(con, 'SELECT COUNT(*) FROM assertions'):,}  (all with sheet + cell)")
        print(f"entities             {q1(con, 'SELECT COUNT(*) FROM entities'):,}"
              f"   chainage-indexed {q1(con, 'SELECT COUNT(*) FROM entities WHERE ch_from_m IS NOT NULL'):,}"
              f"   outside extent {q1(con, 'SELECT COUNT(*) FROM entities WHERE in_extent=0')}")
        tiers = dict(con.execute("SELECT tier, COUNT(*) FROM resolutions GROUP BY tier").fetchall())
        print(f"resolution tiers     {tiers}   active: {'+'.join(config.RESOLUTION_TIERS)}")
        print("hand check (30 entities):")
        for name, r in results.items():
            mp = "—" if r["merge_precision"] is None else f"{r['merge_precision']:.0%} of {r['merges_checked']}"
            print(f"   {name:6} precision {r['accuracy']:.0%} ({r['correct']}/{r['n_decided']} decided,"
                  f" {r['n_unsure']} unsure)   merge precision {mp}")
        print("first chainage-indexed entities in the explorer:")
        for e in con.execute("SELECT * FROM entities WHERE ch_from_m IS NOT NULL ORDER BY ch_from_m, entity_type LIMIT 6"):
            to = f"–{format_chainage(e['ch_to_m'])}" if e["ch_to_m"] != e["ch_from_m"] else ""
            print(f"   {format_chainage(e['ch_from_m'])}{to:9} {e['datum']:7} {e['entity_type']:18} {e['entity_key']}")
