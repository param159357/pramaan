"""The 30-mutation catalogue for the overnight run (docs/MUTATION.md).

Ten defect kinds, three mutations each. Every mutation names the check(s) built to report it, so a miss
is a miss of a check that exists — never a defect nobody wrote a check for. Two suites run from it:

  Suite A  end to end: samples/ is copied to a temporary folder, the one file is mutated there, and the
           whole pipeline runs from an empty database (ingest of every document, resolution, every check)
  Suite B  logic only: the same change is written into the assertion layer of the baseline database (and,
           for PDF text, into the stored page text); no reader runs

`expect`:
  "new"      detected when a target check emits a finding the baseline does not have, or one of its
             baseline findings changes (title, summary or detail)
  "cleared"  the reverse test: the mutation repairs a defect the baseline reports, so a target check's
             baseline finding must change or disappear (and nothing new be added for it)
"""
from __future__ import annotations

from dataclasses import dataclass

COST = "Cost Estimate - Road works (R4) (15.09.2026).xlsx"
CURVES = "Curve Reports NH-753B.xlsx"
SCHED_B = "Schedule B (NH-753B).pdf"
SCHED_D = "Schedule D (NH-753B).pdf"
PROFILE = "NH 753B - Plan & Profile.pdf"
PAVEMENT = "NH 753B - Pavement Design Report.pdf"


@dataclass(frozen=True)
class Cell:
    sheet: str
    cell: str


@dataclass(frozen=True)
class PdfSpan:
    """The text span on `page` (1-based; None = the first page holding `near`) that contains `old`.

    With `near`, the span closest to the span containing that anchor text is taken (a HIP block's own
    'e(%) = 5.0', not the next block's); otherwise the `nth` such span in reading order. The whole span is
    rewritten with `old` replaced by the mutation's new value, so the line re-extracts as one line.
    """
    page: int | None
    old: str
    near: str | None = None
    nth: int = 0
    exact: bool = False      # the span's text is exactly `old` (a superscript exponent, a bare unit)


@dataclass(frozen=True)
class M:
    id: str
    kind: str              # the defect family, as the overnight brief names it
    checks: tuple          # the check(s) built to report it
    file: str
    target: Cell | PdfSpan
    old: object
    new: object
    what: str
    expect: str = "new"
    text_edit: tuple | None = None   # Suite B: the same change in the stored page text, as (old, new), unique on the page


CATALOGUE: list[M] = [
    # 1 ---- MCW VOL earthwork quantity +5 % (I-01 reconciles the two total pairs with the station columns
    #        and with the measurement sheet that consumes them)
    M("A01", "MCW VOL quantity +5%", ("I-01",), COST, Cell("MCW VOL", "M3"), 1252034.4999999986, 1314636.22,
      "MCW VOL first Total Cut ×1.05: 12,52,034.50 → 13,14,636.22 cum"),
    M("A02", "MCW VOL quantity +5%", ("I-01",), COST, Cell("MCW VOL", "M4"), 1731082.900000003, 1817637.05,
      "MCW VOL first Total Fill ×1.05: 17,31,082.90 → 18,17,637.05 cum"),
    M("A03", "MCW VOL quantity +5%", ("I-01",), COST, Cell("MCW VOL", "M6"), 961840.6000000001, 1009932.63,
      "MCW VOL second Total Cut ×1.05: 9,61,840.60 → 10,09,932.63 cum"),
    # 2 ---- Schedule B chainage shifted 10 m
    M("B01", "Schedule B chainage +10 m", ("P-13", "P-07"), SCHED_B, PdfSpan(14, "117+240"), "117+240", "117+250",
      "Schedule B §TCS table p14 row 1 end 117+240 → 117+250 (length still printed 570)",
      text_edit=('116+670 117+240 570', '116+670 117+250 570')),
    M("B02", "Schedule B chainage +10 m", ("A-01", "A-02"), SCHED_B, PdfSpan(49, "116+840"), "116+840", "116+850",
      "Schedule B p49 row 1 end 116+840 → 116+850 (length still printed 90)",
      text_edit=('116+750 116+840 90', '116+750 116+850 90')),
    M("B03", "Schedule B chainage +10 m", ("R-09",), SCHED_B, PdfSpan(12, "136+310"), "136+310", "136+320",
      "Schedule B §2.9.3 LVUP 4 136+310 → 136+320 (DPR Table 6-11 and drawings say 136+305)",
      text_edit=('4 136+310 22.50', '4 136+320 22.50')),
    # 3 ---- Curve Report radius below R_min
    M("C01", "Curve radius < R_min", ("P-02",), CURVES, Cell("HCR Data ", "J3"), "8696.348m", "200.000m",
      "Curve 2 (100 km/h, R_min 360 m) radius 8696.348 → 200.000 m"),
    M("C02", "Curve radius < R_min", ("P-02",), CURVES, Cell("HCR Data ", "J10"), "301.000m", "220.000m",
      "Curve 8 (80 km/h, R_min 230 m) radius 301.000 → 220.000 m"),
    M("C03", "Curve radius < R_min", ("P-02",), CURVES, Cell("HCR Data ", "J34"), "1000.000m", "340.000m",
      "Curve 22 (100 km/h, R_min 360 m) radius 1000.000 → 340.000 m"),
    # 4 ---- superelevation 9 % on the drawings (R-12 peers; P-06 drawing vs drawing)
    M("S01", "Superelevation 9%", ("R-12", "P-06", "T-04"), PROFILE,
      PdfSpan(25, "e(%) = 5.0", near="HIP CH. 138+398.74"), "5.0", "9.0",
      "Plan & Profile HIP 138+398.74 (R 500, 100 km/h; 6 peers at 5.0 %) e 5.0 → 9.0 %"),
    M("S02", "Superelevation 9%", ("R-12", "P-06", "T-04"), PROFILE,
      PdfSpan(11, "e(%) = 5.0", near="HIP CH. 125+398.34"), "5.0", "9.0",
      "Plan & Profile HIP 125+398.34 (R 400, 80 km/h; 5 peers at 5.0 %) e 5.0 → 9.0 %"),
    M("S03", "Superelevation 9%", ("R-12", "P-06", "T-04"), PROFILE,
      PdfSpan(21, "e(%) = 5.0", near="HIP CH. 134+115.46"), "5.0", "9.0",
      "Plan & Profile HIP 134+115.46 (R 600, 100 km/h; 5 peers at 5.0 %) e 5.0 → 9.0 %"),
    # 5 ---- Mes-MCW(RE) TCS code length
    M("D01", "Mes-MCW(RE) TCS length", ("R-13",), COST, Cell("Mes-MCW(RE)", "F10"), 19031.5, 19100,
      "Mes-MCW(RE) item 1 TCS-1 length 19,031.5 → 19,100 m"),
    M("D02", "Mes-MCW(RE) TCS length", ("R-13",), COST, Cell("Mes-MCW(RE)", "F18"), 3776, 3800,
      "Mes-MCW(RE) item 1 TCS-8A length 3,776 → 3,800 m"),
    M("D03", "Mes-MCW(RE) TCS length", ("R-13",), COST, Cell("Mes-MCW(RE)", "F21"), 200, 210,
      "Mes-MCW(RE) item 1 TCS-9A length 200 → 210 m (one of the 7 codes that match the issued schedule)"),
    # 6 ---- span total wrong (Schedule B §7.3.2 span arrangement × span = total)
    M("E01", "Span total wrong", ("I-10",), SCHED_B, PdfSpan(41, "90.00"), "90.00", "91.00",
      "Schedule B p41 133+100 viaduct 3 × 30.00 printed total 90.00 → 91.00",
      text_edit=('133+100 3 x 30.00 90.00', '133+100 3 x 30.00 91.00')),
    M("E02", "Span total wrong", ("I-10",), SCHED_B, PdfSpan(41, "150.00"), "150.00", "151.50",
      "Schedule B p41 133+700 viaduct 5 × 30.00 printed total 150.00 → 151.50",
      text_edit=('5 x 30.00 150.00', '5 x 30.00 151.50')),
    M("E03", "Span total wrong", ("I-10",), SCHED_B, PdfSpan(41, "70.00"), "70.00", "72.00",
      "Schedule B p41 135+540 bridge 2 × 35.00 printed total 70.00 → 72.00",
      text_edit=('2 x 35.00 70.00', '2 x 35.00 72.00')),
    # 7 ---- RA rate changed (P-15: abstract rate = RA rate of its reference)
    M("F01", "RA rate changed", ("P-15",), COST, Cell("RA", "C10"), "1811.39", "1900.00",
      "RA 4.1.A.v GSB-V rate Rs 1,811.39 → 1,900.00"),
    M("F02", "RA rate changed", ("P-15",), COST, Cell("RA", "C12"), "1825.12", "1916.38",
      "RA 4.14.A WMM rate Rs 1,825.12 → 1,916.38"),
    M("F03", "RA rate changed", ("P-15",), COST, Cell("RA", "C4"), "148.77", "156.21",
      "RA 3.16 embankment-from-borrow rate Rs 148.77 → 156.21"),
    # 8 ---- design speed on the drawing (P-05 drawing vs Curve Report; P-06 drawing vs drawing)
    M("G01", "Drawing design speed", ("P-05", "P-06"), PROFILE,
      PdfSpan(12, "Design Speed (V) = 80 km/h", near="HIP CH. 126+689.83"), "80", "100",
      "Plan & Profile HIP 126+689.83 (R 400) design speed 80 → 100 km/h; Curve Report says 80"),
    M("G02", "Drawing design speed", ("P-05", "P-06"), PROFILE,
      PdfSpan(14, "Design Speed (V) = 80 km/h", near="HIP CH. 128+610.05"), "80", "100",
      "Plan & Profile HIP 128+610.05 (R 500) design speed 80 → 100 km/h; Curve Report says 80"),
    M("G03", "Drawing design speed", ("P-05", "P-06"), PROFILE,
      PdfSpan(None, "Design Speed (V) = 100 km/h", near="HIP CH. 123+306.05"), "100", "80",
      "Plan & Profile HIP 123+306.05 (R 1000) design speed 100 → 80 km/h; Curve Report says 100"),
    # 9 ---- Schedule D IRC code
    M("H01", "Schedule D IRC code", ("T-01",), SCHED_D, PdfSpan(2, "SP:84-2019), referred to as Manual"), "84", "87",
      "Schedule D Annexure-I §1(a) 'the Manual' IRC:SP:84-2019 → IRC:SP:87-2019 (six-laning)",
      text_edit=('SP:84-2019), referred to as Manual', 'SP:87-2019), referred to as Manual')),
    M("H02", "Schedule D IRC code", ("T-01",), SCHED_D, PdfSpan(1, "IRC: SP: 73 - 2018"), "73", "87",
      "Schedule D cl. 2(a) 'the manual' IRC:SP:73-2018 → IRC:SP:87-2018 (six-laning)",
      text_edit=('IRC: SP: 73 - 2018', 'IRC: SP: 87 - 2018')),
    M("H03", "Schedule D IRC code (reverse)", ("T-01",), SCHED_D, PdfSpan(1, "IRC: SP: 73 - 2018"), "73", "84",
      "Schedule D cl. 2(a) IRC:SP:73-2018 → IRC:SP:84-2018: both definitions now name the four-laning manual",
      expect="cleared", text_edit=('IRC: SP: 73 - 2018', 'IRC: SP: 84 - 2018')),
    # 10 ---- T-07 reverse: a wrong unit label corrected; the finding must lose it
    M("U01", "Unit label corrected (T-07 reverse)", ("T-07",), PAVEMENT,
      PdfSpan(53, "MPa", near="K Value of Sub grade", exact=True), "MPa", "MPa/m",
      "Pavement Design Report p53 'K Value of Sub grade 55 MPa' → 'MPa/m' (p82 still prints MPa)", expect="cleared",
      text_edit=('Sub grade 55 MPa', 'Sub grade 55 MPa/m')),
    M("U02", "Unit label corrected (T-07 reverse)", ("T-07",), PAVEMENT,
      PdfSpan(55, "2", near="Moment of Inertia of Dowel Bar", exact=True), "2", "4",
      "Pavement Design Report p55 'Moment of Inertia of Dowel Bar I 51471.85 mm²' → 'mm⁴' (p56, p84, p85 unchanged)",
      expect="cleared",
      text_edit=('51471.85 mm2', '51471.85 mm4')),
    M("U03", "Unit label corrected (T-07 reverse)", ("T-07",), PAVEMENT,
      PdfSpan(58, "3", near="Cross Sectional Area of Tie Bar", exact=True), "3", "2",
      "Pavement Design Report p58 'Cross Sectional Area of Tie Bar Acs 113.097 mm³' → 'mm²' (p87 unchanged)",
      expect="cleared",
      text_edit=('113.097 mm3', '113.097 mm2')),
]

# Null controls for Suite A: the file round trip with no change. Any observation that moves is a harness
# defect, not a detection.
NULLS: list[M] = [
    M("N01", "null", (), COST, Cell("RA", "C10"), "1811.39", "1811.39", "workbook re-zipped, one cell rewritten with its own value"),
    M("N02", "null", (), SCHED_B, PdfSpan(41, "90.00"), "90.00", "90.00", "Schedule B span rewritten with its own text"),
    M("N03", "null", (), PROFILE, PdfSpan(25, "e(%) = 5.0", near="HIP CH. 138+398.74"), "5.0", "5.0",
      "rotated drawing span rewritten with its own text"),
]

assert len(CATALOGUE) == 30 and len({m.id for m in CATALOGUE}) == 30
