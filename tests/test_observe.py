"""Priority and confidence are two axes. Build plan §11 non-negotiables 2 and 3."""
import inspect
import re
from pathlib import Path

import pytest

from app.observe import priority as P
from app.observe.confidence import band, confidence
from app.observe.observation import FINDING, PASS, Observation

ROOT = Path(__file__).resolve().parent.parent


def test_safety_critical_at_confidence_0_3_is_still_critical():
    """Non-negotiable 2: priority and confidence never multiply."""
    o = Observation(check_id="T-04", family="technical", status=FINDING, title="t", summary="s",
                    impact=P.SAFETY_CRITICAL, base_priority=P.MINOR, method="exact",
                    evidence=[{"confidence": 0.3}])
    d = o.finalize()
    assert d["confidence"] == pytest.approx(0.3)
    assert d["confidence_band"] == "LOW"
    assert d["priority"] == "CRITICAL"


def test_priority_takes_no_confidence_argument():
    assert "confidence" not in inspect.signature(P.priority).parameters


@pytest.mark.parametrize("conf", [1.0, 0.9, 0.5, 0.3, 0.05])
def test_priority_identical_across_confidence(conf):
    o = Observation(check_id="X", family="f", status=FINDING, title="t", summary="s", impact=P.QUANTITY,
                    base_priority=P.MAJOR, magnitude={"share": 0.38}, evidence=[{"confidence": conf}])
    assert o.finalize()["priority"] == "CRITICAL"


def test_escalation_rules():
    assert P.priority(P.FINANCIAL, P.MAJOR, {"rupees": 6.23e7}) == P.CRITICAL
    assert P.priority(P.FINANCIAL, P.MAJOR, {"rupees": 9e6}) == P.MAJOR
    assert P.priority(P.QUANTITY, P.MAJOR, {"share": 0.38}) == P.CRITICAL
    assert P.priority(P.QUANTITY, P.MAJOR, {"share": 0.10}) == P.MAJOR
    assert P.priority(P.DOCUMENTATION, P.MAJOR, {"rupees": 1e12}) == P.MAJOR
    with pytest.raises(ValueError):
        P.priority("LOSS_OF_SOMETHING", P.MAJOR)


def test_passes_are_info_and_confidence_bands():
    o = Observation(check_id="P-07", family="r", status=PASS, title="t", summary="s", impact=P.CONTRACTUAL,
                    base_priority=P.CRITICAL)
    assert o.finalize()["priority"] == "INFO"
    assert confidence([1.0, 0.85], "exact") == 0.85
    assert confidence([], "alignment") == 0.8
    assert (band(0.8), band(0.79), band(0.49)) == ("HIGH", "MEDIUM", "LOW")


def test_observation_citing_chainage_must_state_datum():
    """Non-negotiable 5: no finding ships without its datum."""
    o = Observation(check_id="R-01", family="r", status=FINDING, title="t", summary="s", cites_chainage=True)
    with pytest.raises(ValueError, match="datum"):
        o.finalize()


def test_word_loss_appears_nowhere_in_the_product():
    """Non-negotiable 3. Variance is 'potential financial exposure pending reconciliation'."""
    rx = re.compile(r"\blos(s|ses)\b", re.I)
    hits = []
    for p in list((ROOT / "app").rglob("*")) + [ROOT / "README.md"]:
        if p.is_file() and p.suffix in {".py", ".html", ".css", ".js", ".md", ".txt"}:
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()}")
    assert not hits, "\n".join(hits)
