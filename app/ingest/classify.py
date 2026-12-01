"""Document role from filename and first-page text. Page class lives in pdf.classify_page."""
from __future__ import annotations

import re

# (role, label, pattern). First match wins; checked against filename, then first-page text.
ROLES: list[tuple[str, str, re.Pattern]] = [(r, l, re.compile(p, re.I)) for r, l, p in [
    ("TCS_SCHEDULE", "TCS Schedule", r"\bTCS\s+Schedule\b"),
    ("SCHEDULE_A", "Schedule A", r"\bSchedule[\s-]*A\b"),
    ("SCHEDULE_B", "Schedule B", r"\bSchedule[\s-]*B\b"),
    ("SCHEDULE_C", "Schedule C", r"\bSchedule[\s-]*C\b"),
    ("SCHEDULE_D", "Schedule D", r"\bSchedule[\s-]*D\b"),
    ("PATSC", "PATSC presentation", r"\bPATSC\b"),
    ("COST_ESTIMATE", "Cost Estimate", r"cost\s+estimate"),
    ("CURVE_REPORT", "Curve Report", r"curve\s+report"),
    ("DPR", "DPR Main Report", r"\bDPR\b|detailed project report"),
    ("PAVEMENT", "Pavement Design Report", r"pavement\s+design"),
    ("TRAFFIC", "Traffic Survey Report", r"traffic\s+survey"),
    ("PLAN_PROFILE", "Plan & Profile", r"plan\s*&\s*profile"),
    ("ROAD_FURNITURE", "Road Furniture Drawing", r"road\s+furniture"),
    ("ALIGNMENT", "Alignment KMZ", r"\.kmz$"),
    ("TCS_DRAWINGS", "TCS drawings", r"\bTCS\b"),
]]


def classify_document(filename: str, first_text: str = "") -> tuple[str, str]:
    for source in (filename, first_text[:2000]):
        for role, label, pat in ROLES:
            if pat.search(source):
                return role, label
    return "OTHER", "Other"
