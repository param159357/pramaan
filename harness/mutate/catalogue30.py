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
    fmt: tuple | None = None         # format mutation (Suite A2): (op, params) — how the file writes the new value
    mention: tuple = ()              # format mutations: a hit must cite one of these (commas ignored)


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


# ---- Suite A2: format mutations -------------------------------------------------------------------------
# The same kind of value change as above, written the way real documents make it hard to read. The value
# change is what Suite B injects (target/old/new/text_edit, extraction bypassed); `fmt` is how the Suite A
# copy of the file carries it. A detection must cite the new value (`mention`), so a format change that only
# disturbs a check's other output is never counted as a catch.
SPAN_TBL = "Schedule B §7.3.2 p41 Major Bridges"
FORMAT: list[M] = [
    M("X01", "Number broken over two lines (FN-3)", ("I-10",), SCHED_B, PdfSpan(41, "150.00"), "150.00", "151.50",
      f"{SPAN_TBL} row 2 total 150.00 → 151.50, printed '151.' with '50' on the line below",
      text_edit=('5 x 30.00 150.00', '5 x 30.00 151.50'), fmt=("split2", dict(first="151.", second="50")),
      mention=("151.5",)),
    M("X02", "Span and total in one cell ('3 x 35.35 106.06')", ("I-10",), SCHED_B, PdfSpan(41, "70.00"), "70.00", "72.00",
      f"{SPAN_TBL} row 3 total 70.00 → 72.00, moved into the arrangement cell: '2 x 35.00 72.00'",
      text_edit=('2 x 35.00 70.00', '2 x 35.00 72.00'), fmt=("join", dict(into="2 x 35.00")), mention=("72.0",)),
    M("X03", "Two cells merged", ("P-15",), COST, Cell("RA", "C12"), "1825.12", "1916.38",
      "RA 4.14.A WMM rate 1,825.12 → 1,916.38, rate cell merged with the unit cell (C12:D12, 'Cum' lost)",
      fmt=("xl_merge", dict(other="D12")), mention=("1916.38",)),
    M("X04", "Column header renamed", ("P-02",), CURVES, Cell("HCR Data ", "J10"), "301.000m", "220.000m",
      "HCR Data header 'Radius' → 'Curve Radius (m)'; curve 8 (80 km/h) radius 301 → 220 m",
      fmt=("xl_cells", dict(cells={"J1": "Curve Radius (m)"})), mention=("220",)),
    M("X05", "Row pushed to a continuation page", ("I-10",), SCHED_B, PdfSpan(41, "90.00", nth=1), "90.00", "91.00",
      f"{SPAN_TBL} row 5 (160+670) total 90.00 → 91.00, and the row moved alone to a new page after p41, no header",
      text_edit=('160+670 3 x 30.00 90.00', '160+670 3 x 30.00 91.00'),
      fmt=("move_rows", dict(first="160+670", last="160+670")), mention=("91.0",)),
    M("X06", "Footnote marker on the number", ("I-10",), SCHED_B, PdfSpan(41, "90.00"), "90.00", "91.00",
      f"{SPAN_TBL} row 1 total 90.00 → '91.00*'",
      text_edit=('133+100 3 x 30.00 90.00', '133+100 3 x 30.00 91.00'),
      fmt=("text", dict(replace=[("90.00", "91.00*")])), mention=("91.0",)),
    M("X07", "'Rs.' prefix (the R-06 bug)", ("P-15",), COST, Cell("RA", "C4"), "148.77", "156.21",
      "RA 3.16 embankment rate 148.77 → 'Rs. 156.21' (text cell)",
      fmt=("xl_cells", dict(value="Rs. 156.21")), mention=("156.21",)),
    M("X08", "Thousands separators added", ("I-01",), COST, Cell("MCW VOL", "M3"), 1252034.4999999986, 1314636.22,
      "MCW VOL first Total Cut ×1.05 written as text '13,14,636.22'",
      fmt=("xl_cells", dict(value="13,14,636.22")), mention=("1314636.22",)),
    M("X09", "Drawing text direction changed", ("R-12", "P-06"), PROFILE,
      PdfSpan(25, "e(%) = 5.0", near="HIP CH. 138+398.74"), "5.0", "9.0",
      "Plan & Profile HIP 138+398.74 e 5.0 → 9.0 %, the line set at 90° to the rest of its HIP block",
      fmt=("direction", {}), mention=("9.0",)),
    M("X10", "Chainage format 136+320 → 136.320", ("R-09",), SCHED_B, PdfSpan(12, "136+310"), "136+310", "136+320",
      "Schedule B §2.9.3 LVUP 4 136+310 → 136+320, printed as '136.320'",
      text_edit=('4 136+310 22.50', '4 136+320 22.50'),
      fmt=("text", dict(replace=[("136+310", "136.320")])), mention=("136+320", "136.320", "136320")),
    M("X11", "Table split over two pages", ("I-10",), SCHED_B, PdfSpan(40, "32.0", near="158+450"), "32.0", "33.0",
      "Schedule B §7.3.1 p40 minor bridges: rows 10–18 moved to a new page with the header repeated; row 14 "
      "(158+450, 4 × 8.0) total 32.0 → 33.0",
      text_edit=('158+450 4 x 8.0 32.0', '158+450 4 x 8.0 33.0'),
      fmt=("move_rows", dict(first="142+054", last="168+410", header=("Total Proposed", "(m)"))), mention=("33.0",)),
    M("X12", "Blank row inside the table", ("P-02",), CURVES, Cell("HCR Data ", "J107"), "2000.000m", "300.000m",
      "HCR Data: an empty row inserted above row 100; curve 60 (100 km/h, R_min 360 m) radius 2000 → 300 m",
      fmt=("xl_blank_row", dict(before=100)), mention=("300",)),
    M("X13", "Unit typed into the value cell", ("R-13",), COST, Cell("Mes-MCW(RE)", "F18"), 3776, 3800,
      "Mes-MCW(RE) TCS-8A length 3,776 → '3800 m' (text cell)",
      fmt=("xl_cells", dict(value="3800 m")), mention=("54211.45",)),
    M("X14", "Decimal comma", ("P-15",), COST, Cell("RA", "C10"), "1811.39", "1900.00",
      "RA 4.1.A.v GSB-V rate 1,811.39 → '1900,00' (decimal comma)",
      fmt=("xl_cells", dict(value="1900,00")), mention=("1900",)),
    M("X15", "Label set in bold capitals", ("P-05", "P-06"), PROFILE,
      PdfSpan(12, "Design Speed (V) = 80 km/h", near="HIP CH. 126+689.83"), "80", "100",
      "Plan & Profile HIP 126+689.83 design speed 80 → 100 km/h, the line set as 'DESIGN SPEED (V) = 100 KM/H' in bold",
      fmt=("text", dict(replace=[("Design Speed (V) = 80 km/h", "DESIGN SPEED (V) = 100 KM/H")], font="hebo")),
      mention=("100",)),
]


# ---- Suite A2-fresh: a second, independent set of format mutations ------------------------------------
# Built after the reader fixes that came out of FORMAT (X01–X15), and deliberately different from every one
# of those fifteen formats: none of these repeats a two-line number, 'Rs.', a unit inside the cell, a renamed
# header, a merged value cell, a footnote mark, a continuation page, a turned line, a blank row, '136.320',
# capitals, thousands separators, a decimal comma, a split table or bold. This is the generalisation test the
# reader fixes were not built from. Measured before any reader change.
PROFILE_E = "e(%) = 5.0"
FRESH: list[M] = [
    M("Y01", "Non-breaking spaces around the number", ("I-10",), SCHED_B, PdfSpan(40, "18.0", near="159+885"), "18.0", "19.0",
      "Schedule B §7.3.1 p40 minor bridge 159+885 (3 × 6.0) total 18.0 → 19.0, printed with U+00A0 before and after",
      text_edit=('159+885 3 x 6.0 18.0', '159+885 3 x 6.0 19.0'),
      fmt=("text", dict(replace=[("18.0", " 19.0 ")])), mention=("19.0",)),
    M("Y02", "Two values in one cell, line break between", ("P-13",), SCHED_B, PdfSpan(14, "118+850 119+200"),
      "119+200", "119+210",
      "Schedule B §2.10 p14 TCS row 3 To 119+200 → 119+210 (length still 350), From and To stacked in one cell",
      text_edit=('3 118+850 119+200 350', '3 118+850 119+210 350'),
      fmt=("split2", dict(first="118+850", second="119+210")), mention=("119+210", "119210")),
    M("Y03", "Header in two rows (group row merged above)", ("P-02",), CURVES, Cell("HCR Data ", "J34"),
      "1000.000m", "347.000m",
      "HCR Data: a merged group-header row inserted above the header; curve 22 (100 km/h, R_min 360 m) radius 1000 → 347 m",
      fmt=("xl_insert_row", dict(before=1, cells={"A1": "HORIZONTAL CURVE REPORT", "J1": "RADIUS (m)", "M1": "SPEED"},
                                 merges=["A1:I1", "J1:L1"])), mention=("347",)),
    M("Y04", "Column order changed", ("P-02",), CURVES, Cell("HCR Data ", "J3"), "8696.348m", "213.000m",
      "HCR Data: columns 'Radius' (J) and 'Minimum Radius' (K) swapped, headers with them; curve 2 radius 8696.348 → 213 m",
      fmt=("xl_swap_cols", dict(a="J", b="K")), mention=("213",)),
    M("Y05", "Footer row that looks like data", ("I-10",), SCHED_B, PdfSpan(41, "106.06"), "106.06", "108.06",
      f"{SPAN_TBL} row 4 (147+970, 3 × 35.35) total 106.06 → 108.06, and a 'Total … 508.06' row added under the table",
      text_edit=('3 x 35.35 106.06', '3 x 35.35 108.06'),
      fmt=("respan", dict(pieces=[(0, 0, "108.06"), (-178, 46, "Total"), (0, 46, "508.06")])),
      mention=("108.06",)),
    M("Y06", "Same table printed twice on the page", ("I-10",), SCHED_B, PdfSpan(41, "90.00"), "90.00", "92.00",
      f"{SPAN_TBL} row 1 (133+100, 3 × 30.00) total 90.00 → 92.00; the whole table (header and 5 rows) printed a "
      "second time lower on the same page, with the same change",
      text_edit=('133+100 3 x 30.00 90.00', '133+100 3 x 30.00 92.00'),
      fmt=("dup_region", dict(y0=460, y1=625, dy=165)), mention=("92.0",)),
    M("Y07", "Negative number in brackets", ("P-04",), CURVES, Cell("VCR", "E5"), -0.01463, -0.01563,
      "VCR PVI 2 (117+089.59) grade out −0.01463 → −0.01563, written as '(0.01563)' (accounting negative, text cell)",
      fmt=("xl_cells", dict(value="(0.01563)")), mention=("-0.01563",)),
    M("Y08", "Unit in its own cell after the number", ("I-10",), SCHED_B, PdfSpan(40, "14.0", near="155+103"), "14.0", "15.0",
      "Schedule B §7.3.1 p40 minor bridge 155+103 (2 × 7.0) total 14.0 → 15.0, with 'm' set as a separate cell to its right",
      text_edit=('155+103 2 x 7.0 14.0', '155+103 2 x 7.0 15.0'),
      fmt=("respan", dict(pieces=[(0, 0, "15.0"), (34, 0, "m")])), mention=("15.0",)),
    M("Y09", "Chainage written 'Km 120.210'", ("P-13",), SCHED_B, PdfSpan(14, "119+570 120+200"), "120+200", "120+210",
      "Schedule B §2.10 p14 TCS row 5 To 120+200 → 120+210 (length still 630), both chainages printed 'Km 119.570 Km 120.210'",
      text_edit=('5 119+570 120+200 630', '5 119+570 120+210 630'),
      fmt=("text", dict(replace=[("119+570 120+200", "Km 119.570 Km 120.210")])), mention=("120+210", "120210")),
    M("Y10", "Wide gap between label and value on the drawing", ("R-12", "P-06"), PROFILE,
      PdfSpan(11, PROFILE_E, near="HIP CH. 125+398.34"), "5.0", "9.0",
      "Plan & Profile HIP 125+398.34 e 5.0 → 9.0 %, the value set about 17 pt past 'e(%) =' (two spans, not one)",
      fmt=("respan", dict(pieces=[(0, 0, "e(%) ="), (30, 0, "9.0")])), mention=("9.0",)),
    M("Y11", "Sheet renamed", ("P-15",), COST, Cell("RA", "C10"), "1811.39", 1900.0,
      "Cost Estimate sheet 'RA' renamed 'Rate Analysis' (formulas that point at it follow); GSB-V rate 1,811.39 → 1,900.00",
      fmt=("xl_rename_sheet", dict(to="Rate Analysis")), mention=("1900",)),
    M("Y12", "Merged cell in the middle of a data row", ("P-02",), CURVES, Cell("HCR Data ", "J10"), "301.000m", "217.000m",
      "HCR Data row 10 (curve 8): cells D10:F10 merged inside the row (E, F emptied); radius 301 → 217 m",
      fmt=("xl_merge_range", dict(range="D10:F10")), mention=("217",)),
    M("Y13", "Value set in italic", ("P-05", "P-06"), PROFILE,
      PdfSpan(14, "Design Speed (V) = 80 km/h", near="HIP CH. 128+610.05"), "80", "100",
      "Plan & Profile HIP 128+610.05 design speed 80 → 100 km/h, the line set in Helvetica-Oblique",
      fmt=("text", dict(replace=[("80 km/h", "100 km/h")], font="heit")), mention=("100",)),
    M("Y14", "An extra empty column inside the table", ("P-02",), CURVES, Cell("HCR Data ", "J42"), "350.000m", "209.000m",
      "HCR Data: an empty column inserted before 'Radius' (J → K, every column right of it shifted); curve 26 "
      "(80 km/h, R_min 230 m) radius 350 → 209 m",
      fmt=("xl_insert_col", dict(before="J")), mention=("209",)),
    M("Y15", "Date format changed", ("I-19",), PAVEMENT, PdfSpan(12, "random sampling basis on 22"), "22", "24",
      "Pavement Design Report p12 axle-load survey date 22nd April 2026 → 24 April 2026, written '24/04/2026'",
      text_edit=('22nd April 2026', '24th April 2026'),
      fmt=("replace_spans", dict(also=["nd", " April 2026, and measurements "],
                                 text="carried out over a 24-hour period on a random sampling basis on 24/04/2026, and measurements")),
      mention=("24 April",)),
]

assert len(FRESH) == 15 and len({m.id for m in FRESH}) == 15
