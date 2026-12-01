"""Day 5 acceptance (build plan §8): the quantity engine.

Done when: the Mes-MCW(RE) TCS length table is reconciled per code against the issued TCS
Schedule (R-13: 54,187.45 m vs 56,230 m, 12 of 19 codes differ, 7 exact, every difference
negative), the difference is priced at the RA rate of each affected item, and I-01 — the two
unreconciled earthwork totals in MCW VOL — is priced at the RA rates to Rs 6.23 Cr.

Uploads the cost estimate and the TCS Schedule. Skipped when samples/ is absent.
"""
from __future__ import annotations

import html
import json
import re

import pytest


@pytest.fixture(scope="module")
def env(cost_case):
    return cost_case


def one(con, case_id, check_id, status):
    rows = con.execute("SELECT * FROM observations WHERE case_id=? AND check_id=? AND status=?",
                       (case_id, check_id, status)).fetchall()
    assert len(rows) == 1, (check_id, status, [r["title"] for r in rows])
    return rows[0]


def test_measurement_and_abstract_sheets_loaded_with_cells(env):
    _, case_id, con = env
    n = dict(con.execute("SELECT entity_type, COUNT(DISTINCT record_id) FROM assertions WHERE case_id=? AND sheet"
                         " IN ('Mes-MCW(RE)', 'Abs-MCW(RE)') GROUP BY entity_type", (case_id,)).fetchall())
    assert n["MEASURE_ITEM"] == 17 and n["BOQ_ITEM"] == 17 and n["MEASURE_ROW"] == 220
    a = con.execute("SELECT * FROM assertions WHERE case_id=? AND sheet='Mes-MCW(RE)' AND attribute='length_m'"
                    " AND entity_type='MEASURE_LENGTH_SUM' ORDER BY row_no LIMIT 1", (case_id,)).fetchone()
    assert a["cell"] == "F29" and float(a["value_norm"]) == 54187.45


def test_ra_reads_the_first_rate_column(env):
    """Two columns headed RATE in RA: the second no longer overwrites the first."""
    _, case_id, con = env
    r = {x["attribute"]: x for x in con.execute(
        "SELECT * FROM assertions WHERE case_id=? AND sheet='RA' AND row_no=16", (case_id,))}
    assert r["rate"]["cell"] == "C16" and r["rate"]["value_norm"] == "37.11"
    assert r["rate_alt"]["cell"] == "H16" and r["rate_alt"]["value_norm"] == "37.17"


def test_r13_tcs_length_table_vs_issued_schedule(env):
    _, case_id, con = env
    o = one(con, case_id, "R-13", "finding")
    assert "54,187.45 m" in o["title"] and "56,230 m" in o["title"]
    assert "12 of 19 TCS codes short, 7 exact" in o["title"]
    assert o["datum"] == "DESIGN" and o["priority"] == "MAJOR" and o["confidence_band"] == "HIGH"
    d = json.loads(o["detail"])
    assert d["shortfall_m"] == 2042.55 and d["all_negative"] and d["table_item"] == 1
    codes = {c["code"]: c for c in d["codes"]}
    assert codes["TCS-13A"]["measured_m"] == 440 and codes["TCS-13A"]["issued_m"] == 1060
    assert codes["TCS-4"]["difference_m"] == -307 and codes["TCS-1"]["difference_m"] == -293.5
    assert {c for c, r in codes.items() if r["difference_m"] == 0} == {
        "TCS-5", "TCS-6", "TCS-7A", "TCS-7B", "TCS-9A", "TCS-11A", "TCS-11B"}
    # the innocent explanation is stated before anyone else states it
    assert "not '2 km of missing road'" in o["summary"] and "chainage, not TCS code" in o["summary"]


def test_r13_priced_at_ra_rates_only(env):
    _, case_id, con = env
    d = json.loads(one(con, case_id, "R-13", "finding")["detail"])
    items = {i["item"]: i for i in d["items"]}
    assert items[1]["unit"] == "Hectare" and abs(items[1]["quantity_change"] - 2.978) < 1e-3
    assert items[1]["ra_rate"] == 41599 and items[8]["ra_rate"] == 1811.39 and items[13]["ra_rate"] == 11.41
    assert items[11]["rupees"] == 0                     # tack coat 5.2.ii already uses the issued lengths
    # earthen drain is 0.45 / 0.55 of the net length table; the issued length is scaled the same way
    blocks = {(b["item"], b["block"]): b for b in d["blocks"]}
    assert blocks[(2, "Earthen Drain")]["comparison"] == "share" and blocks[(2, "Earthen Drain")]["share"] == 0.45
    assert abs(d["priced_total_rs"] - 51_515_248.78) < 1.0


def test_i15_one_sheet_two_length_tables(env):
    _, case_id, con = env
    o = one(con, case_id, "I-15", "finding")
    assert "item 11 (RA 5.2.ii) uses the issued length on all 17 codes" in o["summary"]
    assert "TCS-13A is 440 m in item 1 and 1,060 m in items 6–8, 15–17" in o["summary"]


def test_i16_printed_length_sum_omits_a_row(env):
    _, case_id, con = env
    o = one(con, case_id, "I-16", "finding")
    assert "53,721.45 m" in o["title"] and "54,901.45 m" in o["title"] and "TCS-13B (1,180 m)" in o["title"]
    assert json.loads(o["detail"])["items"] == [6, 7, 8]


def test_p15_measurement_to_abstract_to_ra_chain_passes(env):
    _, case_id, con = env
    o = one(con, case_id, "P-15", "pass")
    assert "220 measured rows" in o["title"] and "17 of 17 items" in o["title"]
    assert json.loads(o["detail"])["ra_second_rate_column"]["differ"] == 99


def test_i01_two_earthwork_totals_priced_to_6_23_crore(env):
    _, case_id, con = env
    o = one(con, case_id, "I-01", "finding")
    assert o["priority"] == "CRITICAL" and "Rs 6.23 Cr" in o["title"]
    assert "12,52,034.50 / 9,61,840.60" in o["title"] and "17,31,082.90 / 20,67,173.75" in o["title"]
    d = json.loads(o["detail"])
    comps = {c["kind"]: c for c in d["components"]}
    assert comps["cut"]["variance"] == 290193.9 and comps["fill"]["variance"] == 336090.85
    assert comps["cut"]["reconciles_with_columns"] == 1252034.5 and comps["fill"]["used_by_boq"] == 1731082.9
    assert {c["reference"]: c["rate"] for c in comps["cut"]["consumers"]} == {"3.6": 42.48, "3.7": 71.84}
    assert comps["fill"]["consumers"][0]["rate"] == 148.77
    assert round(d["rupees_lower"] / 1e7, 2) == 6.23 and round(d["rupees_split"] / 1e7, 2) == 6.70
    assert "reconciliation request, not a finding of excess" in o["summary"]
    ev = json.loads(o["evidence"])
    assert {e["cell"] for e in ev if e["sheet"] == "MCW VOL"} == {"M3", "M4", "M6", "M7"}


def test_quantity_page_and_csv(env):
    client, case_id, _ = env
    r = client.get(f"/cases/{case_id}/quantity")
    assert r.status_code == 200
    page = html.unescape(r.text)
    for text in ("54,187.45 m", "56,230 m", "−2,042.55 m", "TCS-13A", "likely innocent explanation",
                 "Rs 5.15 Cr", "Rs 6.23 Cr", "Rs 6.70 Cr", "12,52,034.50"):
        assert text in page, text
    assert not re.search(r"\blos(s|ses)\b", page, re.I)
    csv = client.get(f"/cases/{case_id}/quantity.csv").text.splitlines()
    assert csv[0].startswith("boq_item,block,comparison") and len(csv) == 221
    assert ",DESIGN," in csv[1] and csv[1].endswith("Mes-MCW(RE),F10")


def test_every_quantity_finding_cites_sheet_and_cell(env):
    _, case_id, con = env
    for o in con.execute("SELECT * FROM observations WHERE case_id=? AND status='finding' AND check_id IN"
                         " ('R-13','I-15','I-16','I-01')", (case_id,)):
        ev = json.loads(o["evidence"])
        assert ev and all((e["sheet"] and e["cell"]) or e["page_no"] for e in ev), o["title"]


def test_report(env, capsys):
    """Prints the Day 5 summary when run with -s."""
    _, case_id, con = env
    with capsys.disabled():
        print("\nDay 5 — quantity engine")
        for cid in ("R-13", "I-15", "I-16", "P-15", "I-01"):
            for o in con.execute("SELECT * FROM observations WHERE case_id=? AND check_id=?", (case_id, cid)):
                print(f"  {cid:5} {o['status']:8} {o['priority']:8} {o['title']}")
