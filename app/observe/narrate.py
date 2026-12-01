"""Narration: a plain-language paragraph for a finding, rendered on the page and in the PDF.

Narration is presentation only. It reads a stored observation and returns text; it never writes,
never runs inside a check, and never changes a priority, a confidence or a figure. Switching it off
(PRAMAAN_NARRATION=0) must leave every observation byte-identical — tests/test_day6_acceptance.py
proves that. It is a deterministic template, not a language model.
"""
from __future__ import annotations

import json
import os

IMPACT_TEXT = {"SAFETY_CRITICAL": "it bears on a safety parameter of the design",
               "CONTRACTUAL": "it concerns what the contract schedules bind the concessionaire to",
               "QUANTITY": "it drives measured quantities", "FINANCIAL": "it drives cost",
               "DOCUMENTATION": "it affects traceability and document control"}


BAND_TEXT = {"HIGH": "highly confident", "MEDIUM": "moderately confident", "LOW": "not confident"}


def enabled() -> bool:
    return os.environ.get("PRAMAAN_NARRATION", "1") != "0"


def narrate(o) -> str | None:
    if not enabled() or o["status"] != "finding":
        return None
    ev = json.loads(o["evidence"] or "[]")
    docs = sorted({e.get("doc") or e.get("doc_id") for e in ev if e.get("doc") or e.get("doc_id")})
    where = (f" The evidence is {len(ev)} cited value{'s' if len(ev) != 1 else ''} in "
             f"{', '.join(docs)}." if ev else "")
    datum = f" Chainages are {o['datum']} chainage." if o["datum"] else ""
    verify = (" Confidence is below the high band, so verify the cited values before sending."
              if o["confidence_band"] != "HIGH" else "")
    return (f"PRAMAAN asks the consultant to reconcile this: {o['title']}. It is ranked {o['priority'].lower()} "
            f"because {IMPACT_TEXT.get(o['impact'], 'of its impact class')}; PRAMAAN is "
            f"{BAND_TEXT.get(o['confidence_band'], 'uncertain whether')} it is true ({o['confidence']:.2f}).{where}{datum}{verify} "
            "This is a reconciliation request, not a determination of error.")
