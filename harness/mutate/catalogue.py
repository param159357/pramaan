"""The published mutation catalogue.

Each mutation plants one defect of a kind a check exists to find, in one sample document, and
names the check that must report it. The same catalogue drives both suites:

  E2E         the source file is edited and the whole pipeline runs from it
  logic-only  the same value is written straight into the stored assertions

A mutation is detected when its target check emits a finding that the unmutated baseline does not
have (a new finding, or an existing one whose title, summary or detail changed).
"""
from __future__ import annotations

from dataclasses import dataclass

COST = "Cost Estimate - Road works (R4) (15.09.2026).xlsx"
TCS = "TCS Schedule NH-753B (02-09-2026).pdf"
CURVES = "Curve Reports NH-753B.xlsx"
PROFILE = "NH 753B - Plan & Profile.pdf"

# the documents the baseline case is built from
BASELINE_FILES = [COST, TCS, CURVES, PROFILE]


@dataclass(frozen=True)
class Cell:
    sheet: str
    cell: str


@dataclass(frozen=True)
class PdfText:
    page: int          # 1-based
    text: str          # the exact span text
    nth: int = 0       # occurrence on the page, top to bottom


@dataclass(frozen=True)
class Mutation:
    id: str
    check: str
    file: str
    target: Cell | PdfText
    old: object
    new: object
    defect: str


CATALOGUE: list[Mutation] = [
    # ---- cost estimate: measurement → abstract → RA (P-15, R-13, I-16) ----
    Mutation("M01", "P-15", COST, Cell("Abs-MCW(RE)", "F13"), 1811.39, 1900,
             "abstract rate for GSB no longer the RA rate"),
    Mutation("M02", "P-15", COST, Cell("Mes-MCW(RE)", "I10"), 190315, 190000,
             "measured quantity ≠ Nos × L × W"),
    Mutation("M03", "R-13", COST, Cell("Mes-MCW(RE)", "F14"), 3260, 3200,
             "TCS-5 length in the measurement sheet no longer the issued length"),
    Mutation("M04", "I-16", COST, Cell("Mes-MCW(RE)", "F29"), 54187.45, 54000,
             "printed length sum ≠ Σ of the lengths above it"),
    # ---- cost estimate: earthwork totals, segmentation, cost formula ----
    Mutation("M05", "I-01", COST, Cell("MCW VOL", "M6"), 961840.6, 900000,
             "second earthwork cut total changed"),
    Mutation("M06", "P-13", COST, Cell("TCS Schedule", "D7"), 2000, 2050,
             "segment Length ≠ To − From in the workbook's TCS sheet"),
    Mutation("M07", "I-02", COST, Cell("RECAP (HAM)", "C45"), 12525810372.642488, 12625810372.642488,
             "Total Project Cost changed by Rs 10 Cr"),
    # ---- issued TCS Schedule (PDF text) ----
    Mutation("M08", "P-13", TCS, PdfText(1, "350"), "350", "360",
             "segment Length ≠ To − From in the issued TCS Schedule"),
    Mutation("M09", "R-13", TCS, PdfText(1, "TCS-1", 0), "TCS-1", "TCS-2",
             "first segment re-coded TCS-1 → TCS-2 in the issued schedule"),
    # ---- Curve Report (rule library) ----
    Mutation("M10", "P-02", CURVES, Cell("HCR Data ", "J3"), "8696.348m", "200.000m",
             "horizontal curve radius below R_min for 100 km/h"),
    Mutation("M11", "P-03", CURVES, Cell("VCR", "H5"), "135", "50",
             "crest K below K_min"),
    Mutation("M12", "P-04", CURVES, Cell("VCR", "E6"), "0.01294", "0.01394",
             "grade out of one PVI ≠ grade in of the next"),
    Mutation("M13", "RL-01", CURVES, Cell("VCR DATA", "R3"), "135", "120",
             "the report's stated K_min disagrees with IRC"),
    # ---- Plan & Profile (vector text) ----
    Mutation("M14", "P-01", PROFILE, PdfText(38, "189.483"), "189.483", "189.533",
             "drawn FRL at 150+000 raised 50 mm"),
]

# Null controls: the file round trip with no change. Any observation that moves is a defect of the
# harness, not a detection.
NULL_CONTROLS: list[Mutation] = [
    Mutation("N01", "-", COST, Cell("Abs-MCW(RE)", "F13"), None, None, "workbook re-zipped, no change"),
    Mutation("N04", "-", CURVES, Cell("VCR", "H5"), None, None, "workbook re-zipped, no change"),
    Mutation("N02", "-", TCS, PdfText(1, "350"), "350", "350", "PDF span rewritten with the same text"),
    Mutation("N03", "-", PROFILE, PdfText(38, "189.483"), "189.483", "189.483", "drawing span rewritten with the same text"),
]
