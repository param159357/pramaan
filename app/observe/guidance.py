"""The three fields NHAI names for every finding: severity, code_clause, suggested_action.

severity        CRITICAL / MAJOR / MINOR / ADVISORY. Derived from the priority band unless the check sets
                it: CRITICAL→CRITICAL, MAJOR→MAJOR, MINOR→MINOR, INFO→ADVISORY. Severity, like priority,
                never reads confidence.
code_clause     the IRC / MoRTH / contract clause the check rests on. Left empty where a check rests on
                arithmetic or document control alone — an invented clause number is worse than none.
suggested_action  one line: what the appraising officer does next.

A check may set either text field on its Observation; otherwise the defaults below apply by check id.
"""
from __future__ import annotations

from app.observe import priority as P

CRITICAL, MAJOR, MINOR, ADVISORY = "CRITICAL", "MAJOR", "MINOR", "ADVISORY"
SEVERITIES = (CRITICAL, MAJOR, MINOR, ADVISORY)
_FROM_PRIORITY = {P.CRITICAL: CRITICAL, P.MAJOR: MAJOR, P.MINOR: MINOR, P.INFO: ADVISORY}


def severity_from_priority(priority: str) -> str:
    return _FROM_PRIORITY[priority]


# check id → (code_clause, suggested_action)
GUIDANCE: dict[str, tuple[str | None, str]] = {
    "A-02": (None, "Ask the consultant to correct the printed total or the row that is wrong, and reissue the table."),
    "C-01": (None, "Ask the consultant to confirm whether a row is missing or the table is only misnumbered."),
    "I-01": (None, "Ask the consultant which earthwork total the abstract uses and to reconcile or delete the other."),
    "I-02": (None, "Ask the consultant to correct the printed formula label so it names the lines actually summed."),
    "I-11": (None, "Ask the consultant to renumber the RECAP sections so each identifier is used once."),
    "I-14": ("IRC:SP:84-2019 minimum-radius table, as cited in the Curve Report",
             "Ask the consultant to restate the minimum radius for the curve's own design speed."),
    "I-15": (None, "Ask the consultant why one TCS code is measured at different lengths across BOQ items."),
    "I-16": (None, "Ask the consultant to correct the printed length sum and the quantities that use it."),
    "I-17": (None, "Ask the consultant to reissue the profile sheets with the true EGL readings in those bands."),
    "R-01": (None, "Ask the consultant to rebuild the cost-estimate TCS sheet on the issued TCS Schedule's segments."),
    "R-06": (None, "Ask the consultant to reconcile the DPR cost table with the workbook RECAP and state which governs."),
    "R-12": ("IRC:SP:84-2019 §2 (horizontal alignment — superelevation)",
             "Ask the consultant to state the superelevation rule used and correct the curves that depart from it."),
    "R-13": (None, "Ask the consultant to show the deduction per TCS code and why seven codes carry none."),
    "T-01": ("Schedule D cl. 2(a) vs Schedule D Annexure-I §1; Schedule B §2.1",
             "Ask NHAI to correct Schedule D cl. 2(a) to IRC:SP:84-2019 before bid, so 'the Manual' has one meaning."),
    "T-02": ("Schedule B §2.2; Schedule D §2(i), §2(iii) and Annexure-II",
             "Ask the consultant to state one design-speed basis and make Schedule D's wording match its Annexure-II."),
    "T-03": ("Schedule B §2.2; Schedule D Annexure-II",
             "Ask the consultant to add these stretches to Schedule D Annexure-II or redesign them for 100 km/h."),
    "T-04": ("IRC:SP:84-2019 §2 (horizontal alignment — superelevation)",
             "Ask the consultant to confirm the superelevation at the minimum-radius curve before the drawings are issued."),
    "T-06": (None, "Ask the consultant to correct the chainage range to this project's and confirm the design basis."),
    "T-07": (None, "Ask the consultant to correct the unit labels and confirm the design used the right quantity."),
    "T-08": ("Schedule B §2.3.1; Schedule D Annexure-II",
             "Ask the consultant to declare the curve-improvement stretch in Schedule D or confirm it meets 100 km/h."),
    "T-09": (None, "Ask the consultant to resolve the error cells and confirm no quantity or cost depends on them."),
    "T-10": ("IRC:108-2015 (traffic forecast — growth rates)",
             "Ask the consultant to rederive the growth rate from Gujarat / Maharashtra data and rerun the forecast."),
    "TPL-01": (None, "Ask the consultant to remove the residual template text and reissue the pages."),
}
DEFAULT_ACTION = "Raise as a reconciliation request to the consultant with the cited evidence."


def guidance(check_id: str) -> tuple[str | None, str]:
    return GUIDANCE.get(check_id, (None, DEFAULT_ACTION))
