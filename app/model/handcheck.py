"""Entity-resolution hand check (Day 1 kill criterion).

A fixture lists 30 entities as source references ('Sheet!r12' for a table row,
'Sheet!M3' for a side cell) with a verdict:
  same       the records are one real-world thing   → correct if resolved together
  different  they are distinct                      → correct if resolved apart
  alone      a single record that must stand alone  → correct if its entity has one record
  unsure     evidence conflicts                     → reported, excluded from the score
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from app.ingest.load import SourceRecord
from app.model.resolve import Resolution

REF_RE = re.compile(r"^(?P<sheet>.+)!(?:r(?P<row>\d+)|(?P<cell>[A-Z]{1,3}\d+))$")


@dataclass
class Item:
    item: int
    refs: list[str]
    verdict: str
    evidence: str


@dataclass
class Outcome:
    item: Item
    together: bool | None
    correct: bool | None
    detail: str


def load_items(path: Path | str) -> list[Item]:
    with open(path, newline="", encoding="utf-8") as f:
        return [Item(int(r["item"]), [x.strip() for x in r["records"].split(";")], r["verdict"].strip(),
                     r["evidence"]) for r in csv.DictReader(f)]


def _index(records: list[SourceRecord]) -> dict[str, str]:
    """'Sheet!rN' / 'Sheet!CELL' → record_id."""
    idx: dict[str, str] = {}
    for r in records:
        if r.kind == "side":
            cell = r.record_id.rsplit(":", 1)[-1]
            idx[f"{r.sheet}!{cell}"] = r.record_id
        else:
            idx.setdefault(f"{r.sheet}!r{r.row_no}", r.record_id)
    return idx


def evaluate(items: list[Item], records: list[SourceRecord], resolutions: list[Resolution]) -> dict:
    idx = _index(records)
    ent_of = {r.record_id: r.entity_key for r in resolutions}
    size: dict[str, int] = {}
    for k in ent_of.values():
        size[k] = size.get(k, 0) + 1
    outcomes: list[Outcome] = []
    for it in items:
        missing = [ref for ref in it.refs if ref not in idx]
        if missing:
            outcomes.append(Outcome(it, None, False, f"reference not found: {missing}"))
            continue
        keys = [ent_of[idx[ref]] for ref in it.refs]
        if it.verdict == "alone":
            ok = size[keys[0]] == 1
            outcomes.append(Outcome(it, None, ok, f"entity has {size[keys[0]]} record(s)"))
            continue
        together = len(set(keys)) == 1
        if it.verdict == "same":
            ok = together
        elif it.verdict == "different":
            ok = not together
        else:
            ok = None
        outcomes.append(Outcome(it, together, ok, "resolved together" if together else "resolved apart"))
    decided = [o for o in outcomes if o.correct is not None]
    correct = sum(1 for o in decided if o.correct)
    merged = [o for o in decided if o.together]
    merged_ok = sum(1 for o in merged if o.correct)
    return dict(
        outcomes=outcomes,
        n_items=len(items),
        n_decided=len(decided),
        n_unsure=len(outcomes) - len(decided),
        correct=correct,
        accuracy=correct / len(decided) if decided else None,
        merges_checked=len(merged),
        merge_precision=merged_ok / len(merged) if merged else None,
    )
