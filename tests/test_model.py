"""Unit tests: chainage normalisation, datum conversion, identity, resolution."""
import pytest

from app import config
from app.ingest.load import SourceRecord
from app.model.datum import DatumMap
from app.model.identity import entity_key
from app.model.normalise import format_chainage, norm_structure_type, norm_tcs, parse_chainage
from app.model.resolve import Resolver, discriminating_label


@pytest.mark.parametrize("raw,expected", [
    ("12+500", 12_500), ("12+500.00", 12_500), ("Ch.12/500", 12_500), ("ch 136+100", 136_100),
    ("km 12.500", 12_500), ("116670", 116_670), (116670, 116_670), (136100.0, 136_100),
    ("70+058", 70_058), ("172 + 900", 172_900),
])
def test_parse_chainage(raw, expected):
    assert parse_chainage(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "#REF!", "#N/A", "TCS-1", "12+1500", 3, 2.5, 1_000_000, "abc", True])
def test_parse_chainage_never_guesses(raw):
    assert parse_chainage(raw) is None


def test_format_chainage():
    assert format_chainage(116_670) == "116+670"
    assert format_chainage(70_058) == "70+058"


def test_norm_tcs():
    assert norm_tcs("TCS-1") == "TCS-1"
    assert norm_tcs("tcs 13a") == "TCS-13A"
    assert norm_tcs("TCS13B") == "TCS-13B"
    assert norm_tcs("Retained") == "Retained"
    assert norm_tcs("Plain") is None


@pytest.mark.parametrize("raw,code", [
    ("Minor Bridge", "MINOR_BRIDGE"), ("MNB", "MINOR_BRIDGE"), ("Major Bridge", "MAJOR_BRIDGE"),
    ("Pipe Culvert", "PIPE_CULVERT"), ("Box Culvert", "BOX_CULVERT"), ("LVUP", "LVUP"),
    ("VUP", "VUP"), ("PUP", "PUP"), ("Flyover", "FLYOVER"), ("FOB", "FOB"),
])
def test_structure_vocab(raw, code):
    assert norm_structure_type(raw) == code


def test_lvup_is_not_vup():
    assert norm_structure_type("LVUP 1x12") == "LVUP"


# ---- datum ------------------------------------------------------------------

@pytest.fixture
def dm():
    return DatumMap(config.DATUM_SEED)


def test_datum_anchors_exact(dm):
    assert dm.convert(118_745, "EXISTING", "DESIGN") == 116_670
    assert dm.convert(175_100, "EXISTING", "DESIGN") == 172_900
    assert dm.convert(116_670, "DESIGN", "EXISTING") == 118_745


def test_datum_interpolates_between_anchors(dm):
    mid = dm.convert(146_922, "EXISTING", "DESIGN")
    assert 146_922 - 2_200 <= mid <= 146_922 - 2_075


def test_datum_refuses_outside_anchored_span(dm):
    assert dm.convert(24_580, "EXISTING", "DESIGN") is None
    assert dm.convert(200_000, "EXISTING", "DESIGN") is None


def test_datum_same_datum_identity(dm):
    assert dm.convert(140_000, "DESIGN", "DESIGN") == 140_000


def test_datum_uncertainty_is_anchor_spread(dm):
    assert dm.uncertainty_m("EXISTING", "DESIGN") == 125


def test_sum_invariants(dm):
    assert dm.check_sum_invariant(24_580, 65_420, "EXISTING") is True
    assert dm.check_sum_invariant(22_374, 64_384, "DESIGN") is True
    assert dm.check_sum_invariant(22_374, 64_000, "DESIGN") is False


# ---- identity ---------------------------------------------------------------

def test_entity_key_shapes():
    assert entity_key("NH753B", "MAIN", "MCW", "TCS_SEGMENT", 136_100, 138_100) == \
        "NH753B/MAIN/MCW/TCS_SEGMENT/CH-136100-138100"
    assert entity_key("NH753B", "MAIN", None, "VUP", 130_250, 130_250) == "NH753B/MAIN/ALL/VUP/CH-130250"
    assert entity_key("NH753B", "MAIN", None, "RATE_ITEM", local_id="3.16") == "NH753B/MAIN/ALL/RATE_ITEM/ID-3_16"
    with pytest.raises(ValueError):
        entity_key("NH753B", "MAIN", None, "X")


# ---- resolution -------------------------------------------------------------

def rec(rid, table, etype, ch=None, ch_to=None, local_id=None, label=None, kind="row", converted=False):
    return SourceRecord(rid, kind, table, table.split(":")[0], int(rid.split("r")[-1]) if "r" in rid else 0,
                        etype, None, config.DATUM_DESIGN if ch is not None else None, ch,
                        ch_to if ch_to is not None else ch, local_id, label, converted)


def test_t1_exact_chainage_across_tables():
    rv = Resolver(tiers=("T1", "T2"))
    a = rv.resolve(rec("r1", "A:T1", "VUP", 130_250))
    b = rv.resolve(rec("r2", "B:T1", "VUP", 130_250))
    assert (a.tier, b.tier) == ("NEW", "T1") and a.entity_key == b.entity_key


def test_rows_of_one_table_never_merge():
    rv = Resolver(tiers=("T1", "T2"))
    a = rv.resolve(rec("r1", "A:T1", "PIPE_CULVERT", 165_225))
    b = rv.resolve(rec("r2", "A:T1", "PIPE_CULVERT", 165_225))
    assert a.entity_key != b.entity_key and b.tier == "NEW"


def test_t2_within_tolerance_and_not_beyond():
    rv = Resolver(tiers=("T1", "T2"))
    rv.resolve(rec("r1", "A:T1", "BOX_CULVERT", 165_225))
    assert rv.resolve(rec("r2", "B:T1", "BOX_CULVERT", 165_220)).tier == "T2"
    assert rv.resolve(rec("r3", "C:T1", "BOX_CULVERT", 165_255)).tier == "NEW"


def test_t3_off_by_default_family_does_not_merge():
    rv = Resolver()  # active config: T1+T2
    rv.resolve(rec("r1", "A:T1", "PIPE_CULVERT", 150_730))
    assert rv.resolve(rec("r2", "B:T1", "BOX_CULVERT", 150_730)).tier == "NEW"


def test_t3_when_enabled():
    rv = Resolver(tiers=("T1", "T2", "T3"))
    rv.resolve(rec("r1", "A:T1", "PIPE_CULVERT", 150_730))
    assert rv.resolve(rec("r2", "B:T1", "BOX_CULVERT", 150_740)).tier == "T3"


def test_converted_chainage_is_never_t1():
    rv = Resolver(tiers=("T1", "T2"))
    rv.resolve(rec("r1", "A:T1", "VUP", 130_250))
    r = rv.resolve(rec("r2", "B:T1", "VUP", 130_250, converted=True))
    assert r.tier == "T2" and r.score < 0.9


def test_outside_extent_matches_exactly_or_not_at_all():
    rv = Resolver(tiers=("T1", "T2", "T3", "T4"))
    rv.resolve(rec("r1", "A:T1", "MINOR_BRIDGE", 26_000))
    assert rv.resolve(rec("r2", "B:T1", "MINOR_BRIDGE", 25_978)).tier == "NEW"
    assert rv.resolve(rec("r3", "C:T1", "MINOR_BRIDGE", 26_000)).tier == "T1"


def test_generic_type_label_never_drives_t4():
    assert discriminating_label("Box Culvert") is None
    assert discriminating_label("Flyover") is None
    rv = Resolver(tiers=("T1", "T2", "T3", "T4"))
    rv.resolve(rec("r1", "A:T1", "BOX_CULVERT", 145_500, label="Box Culvert"))
    assert rv.resolve(rec("r2", "B:T1", "BOX_CULVERT", 145_435, label="Box Culvert")).tier == "NEW"


def test_interval_t1_and_t2():
    rv = Resolver(tiers=("T1", "T2"))
    rv.resolve(rec("r1", "A:T1", "TCS_SEGMENT", 136_100, 138_100))
    assert rv.resolve(rec("r2", "B:T1", "TCS_SEGMENT", 136_100, 138_100)).tier == "T1"
    assert rv.resolve(rec("r3", "C:T1", "TCS_SEGMENT", 136_103, 138_098)).tier == "T2"
    assert rv.resolve(rec("r4", "D:T1", "TCS_SEGMENT", 136_100, 138_200)).tier == "NEW"


def test_keyed_t1_and_side_items_merge_on_label():
    rv = Resolver()
    a = rv.resolve(rec("r3", "S:T1:side", "SHEET_TOTAL", local_id="MCW VOL/Total Cut", kind="side"))
    b = rv.resolve(rec("r6", "S:T1:side", "SHEET_TOTAL", local_id="MCW VOL/Total Cut", kind="side"))
    assert b.tier == "T1" and a.entity_key == b.entity_key
