"""Confidence — the second axis. How sure we are the observation is true.

Built from the evidence (each assertion carries its extractor confidence) and from how the
check reached its conclusion. Never combined with priority.
"""
from __future__ import annotations

METHOD = {
    "exact": 1.0,        # identical values compared, or exact arithmetic on stated figures
    "tolerance": 0.95,   # compared within a stated tolerance
    "pattern": 0.85,     # text pattern (placeholders, residual text)
    "alignment": 0.8,    # rows matched across documents by identifier + description
    "fuzzy": 0.7,        # matched on similarity alone
}
HIGH, MEDIUM, LOW = "HIGH", "MEDIUM", "LOW"


def confidence(evidence_conf: list[float], method: str) -> float:
    base = min(evidence_conf) if evidence_conf else 1.0
    return round(base * METHOD[method], 3)


def band(c: float) -> str:
    return HIGH if c >= 0.8 else MEDIUM if c >= 0.5 else LOW
