"""The observation every check emits: a finding, a pass, or an unevaluable check."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.observe import confidence as conf
from app.observe import guidance as gd
from app.observe import priority as prio

FINDING, PASS, UNEVALUABLE = "finding", "pass", "unevaluable"
# looked at, deliberately not reported (e.g. rounding inside a DERIVED column's tolerance)
NOTE = "note"


@dataclass
class Observation:
    check_id: str
    family: str                     # reconciliation | internal | technical | completeness | template
    status: str                     # FINDING | PASS | UNEVALUABLE | NOTE
    title: str
    summary: str
    impact: str = prio.DOCUMENTATION
    base_priority: str = prio.MINOR
    magnitude: dict = field(default_factory=dict)
    method: str = "exact"
    datum: str | None = None        # required when the observation cites chainage
    detail: dict = field(default_factory=dict)
    evidence: list[dict] = field(default_factory=list)
    cites_chainage: bool = False
    key: str = ""                   # disambiguates several observations of one check
    # NHAI's named fields (observe/guidance.py). Unset → derived from priority / the check's defaults.
    severity: str | None = None
    code_clause: str | None = None
    suggested_action: str | None = None

    def finalize(self) -> dict[str, Any]:
        if self.cites_chainage and not self.datum:
            raise ValueError(f"{self.check_id}: an observation that cites chainage must state its datum")
        c = conf.confidence([e.get("confidence", 1.0) for e in self.evidence], self.method)
        p = prio.priority(self.impact, self.base_priority, self.magnitude) if self.status == FINDING else prio.INFO
        oid = f"{self.check_id}-" + hashlib.sha1(f"{self.check_id}|{self.key}|{self.title}".encode()).hexdigest()[:8]
        clause, action = gd.guidance(self.check_id)
        if self.severity is not None and self.severity not in gd.SEVERITIES:
            raise ValueError(f"{self.check_id}: unknown severity {self.severity!r}")
        sev = (self.severity or gd.severity_from_priority(p)) if self.status == FINDING else None
        return dict(obs_id=oid, check_id=self.check_id, family=self.family, status=self.status, title=self.title,
                    summary=self.summary, impact=self.impact, priority=p, confidence=c,
                    confidence_band=conf.band(c), datum=self.datum,
                    detail=json.dumps(self.detail, default=str), evidence=json.dumps(self.evidence, default=str),
                    severity=sev, code_clause=self.code_clause or clause,
                    suggested_action=(self.suggested_action or action) if self.status == FINDING else None)


def ev(row, note: str | None = None, value: Any = None) -> dict:
    """Evidence from an assertion row (sqlite3.Row or dict)."""
    r = dict(row)
    return dict(doc_id=r.get("doc_id"), doc=r.get("doc"), sheet=r.get("sheet"), cell=r.get("cell"),
                page_no=r.get("page_no"), bbox=r.get("bbox"), attribute=r.get("attribute"),
                value=value if value is not None else r.get("value_raw"), note=note,
                confidence=r.get("confidence", 1.0) if r.get("confidence") is not None else 1.0)
