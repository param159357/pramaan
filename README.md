# PRAMAAN

Project Report Appraisal, Measurement, Audit & Analysis — NHAI Innovation Hackathon 8.0.
Plan: `PRAMAAN_BUILD_PLAN.md`. Evidence base: `docs/PHASE0_AUDIT.md`.

`samples/` (the NHAI material) is gitignored and must never be committed.

## Run it

You need Python 3.12 or newer (built and tested on 3.14) and the NHAI sample files in `samples/`. Run these
from the repository root, in Windows PowerShell or cmd:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.cli ingest --case NH753B --name "NH-753B Netrang-Sagbara" samples
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Then open http://127.0.0.1:8000/cases/NH753B/coverage. The ingest step reads all 15 documents and runs every
check. It takes about 4 minutes and writes `data/pramaan.db`. Run it once: the server only reads the database.
On macOS or Linux, use `.venv/bin/python` in place of `.venv\Scripts\python`.

## Day 1 — skeleton, workbook, canonical model

```
.venv\Scripts\python -m app.cli init-db
.venv\Scripts\python -m app.cli ingest "samples/Cost Estimate - Road works (R4) (15.09.2026).xlsx"
.venv\Scripts\python -m app.cli explore <case_id> --chainage-only
.venv\Scripts\python -m app.cli handcheck "samples/Cost Estimate - Road works (R4) (15.09.2026).xlsx" -v
.venv\Scripts\uvicorn app.main:app --reload          # http://127.0.0.1:8000
```

## Day 2 — PDF tables, pptx, first findings

```
.venv\Scripts\python -m app.cli ingest --case nh753b "samples/Cost Estimate - Road works (R4) (15.09.2026).xlsx" "samples/TCS Schedule NH-753B (02-09-2026).pdf" "samples/Schedule A (NH-753B).pdf" "samples/Schedule B (NH-753B).pdf" "samples/Schedule C (NH-753B).pdf" "samples/Schedule D (NH-753B).pdf" "samples/PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx"
.venv\Scripts\python -m app.cli validate nh753b --all
```

Findings, passing checks and unevaluable checks are at `/cases/<case_id>/findings`.

## Day 3 — drawing harvest and the evidence viewer

```
.venv\Scripts\python -m app.cli ingest --case nh753b "samples/Curve Reports NH-753B.xlsx" "samples/NH 753B - Plan & Profile.pdf" "samples/Netrang Road Furniture Drawing.pdf"
.venv\Scripts\python -m app.cli validate nh753b --all
```

Drawing sets (Plan & Profile, Road Furniture, TCS drawings — recognised by filename) are read
from their vector text with PyMuPDF (`app/drawings/`): HIP alignment blocks (`hip.py`) and the
profile band (`profile_band.py`), every reading stored as an assertion with its page and bbox.
The Curve Report's `HCR Data` sheet is loaded as horizontal curves keyed by PI station.

| | Result on the sample package |
|---|---|
| HIP blocks | 98 distinct on Road Furniture, 97 on Plan & Profile, 97 shared |
| Profile band | 2,812 main-line stations at 20 m, 116+680 → 172+900; 19 service-road sheets set aside |
| P-06 drawing vs drawing | 97 of 97 shared HIPs, zero differences (R, Lc, Ls1, Ls2, V, e, Δ, N, E) |
| P-05 drawing vs Curve Report | R and V identical at 72 of 72 HIPs with a PI within 3 m; 26 spiral HIPs not compared |
| I-13 overlapping profile sheets | finding: 24 EGL-at-15 m readings differ between sheets 5/6 and 7/8 |

Every page-cited evidence row links to the evidence viewer
(`/cases/<case_id>/evidence?doc_id=…&page=…&bbox=…`): the page rendered with the stored bbox
highlighted, rotation applied.

## Day 4 — profile re-derivation and the rule library

Same three documents as Day 3; the Curve Report's `VCR` / `VCR DATA` sheets now load as PVIs.
Open `/cases/<case_id>/geometry`: the profile overlay and residual plot (DEMO 1), the rule
results, and the superelevation table (DEMO 3). `/cases/<case_id>/profile.csv` is the table view.

The rule library (`app/rules/irc.py`, `app/rules/geometric.py`) writes its IRC constants as
code; R_min and K_min are each checked against the minimum the Curve Report states beside every
curve before any curve is judged (RL-01).

| Check | Result on the sample package |
|---|---|
| P-01 profile from 132 PVIs vs drawn FRL | 2,643 stations, mean 0.4 mm, max 2.3 mm, none above 5 mm |
| RL-01 rule self-validation | K_min 127/127, R_min 99/99; 1 curve states the 100 km/h minimum on an 80 km/h curve (I-14) |
| P-02 / P-03 / P-04 / P-14 | R ≥ R_min 100/100 · K ≥ K_min on 65 crests + 65 sags · 131/131 grades continuous · all within 3.3 % |
| R-12 superelevation peers | finding: 230, 250, 301, 350 m at 80 km/h each carry both 5 % and 7 % |
| T-04 | finding: R = 230 m (project minimum at 80 km/h) receives 5 % at 138+724.65 where its three peers receive 7 % |

## Day 5 — quantity engine

Needs the cost estimate and the issued TCS Schedule (both in the Day 2 upload). Open
`/cases/<case_id>/quantity`; `/cases/<case_id>/quantity.csv` lists every measured row with the quantity
it would carry at the issued length.

`app/ingest/measurement.py` reads `Mes-MCW(RE)` and `Abs-MCW(RE)` directly — BOQ items, TCS length
blocks, printed length sums, Total / Say and the input rows — every value with its sheet and cell.
`app/quantity/` re-measures each TCS row at the issued schedule length with Nos, width and depth held
fixed (`derive.py`) and prices the change at the item's `RA` rate (`rates.py`; no other rate source).
Earthen-drain blocks are a constant share (0.45 / 0.55) of the sheet's own length table, so the issued
length is scaled by the same share.

| Check | Result on the sample package |
|---|---|
| R-13 Mes-MCW(RE) TCS lengths vs issued TCS Schedule | 54,187.45 m vs 56,230 m; 12 of 19 codes short (every one negative), 7 exact; re-measured and priced at RA rates, Rs 5.15 Cr pending reconciliation. Worded with the structure-deduction explanation first |
| I-15 one sheet, two length tables | item 11 (tack coat, RA 5.2.ii) uses the issued lengths on all 17 codes while items 1, 6–10, 12–14 reduce them; TCS-13A is 440 m in item 1 and 1,060 m in items 6–8, 15–17 |
| I-16 printed length sum | 53,721.45 m printed in items 6–8, rows add to 54,901.45 m: the sum leaves out TCS-13B |
| P-15 measurement → abstract → RA | 220 rows = Nos × L × W × D; 17/17 Say → abstract quantity, RA rate, amount = quantity × rate |
| I-01 two earthwork totals in MCW VOL | cut 12,52,034.50 / 9,61,840.60, fill 17,31,082.90 / 20,67,173.75; the first pair matches the sheet's columns and feeds the BOQ; Rs 6.23 Cr at the lower excavation rate, Rs 6.70 Cr with cut split soil / rock as the BOQ splits it |

`RA` has two columns headed RATE (C and H, differing on 99 of 166 rows). They no longer collide in the
reader: a repeated header now carries its column (`RATE [col H]`). Every abstract uses column C, and so
does every price here.

Not built: Tier A earthwork from the profile band (the plan's stretch goal; Phase 0 correlation
+0.46 to +0.51 against the workbook's own areas, see build plan §8).

## Day 6 — metrics, ribbon, verify-first queue, exports

```
.venv\Scripts\python -m harness.mutate.run          # about 10 minutes; writes docs/METRICS.md
```

The mutation harness (`harness/mutate/`) plants one known defect at a time in the real sample
documents — 14 mutations across the cost estimate, the issued TCS Schedule, the Curve Report and the
Plan & Profile, each naming the check that must report it (`catalogue.py`) — and scores two suites
separately:

- **E2E**: the source file is edited (one workbook cell rewritten inside the `.xlsx` zip, or one span
  of PDF text redacted and re-set) and the document is re-ingested from it.
- **Logic-only**: the same value is written straight into the stored assertions; no reader runs.

The gap between them is the extraction debt. Null controls round-trip each file type with no change
and must move nothing; they caught the first E2E mutator (re-saving the workbook through openpyxl
rewrites every float at lower precision), which is why the workbook is now edited at the XML of the
one cell. The results are in [`docs/METRICS.md`](docs/METRICS.md), generated from a real run.

| Page | |
|---|---|
| `/cases/<id>/queue` | verify-first queue: every finding by priority, then confidence ascending inside the band (sorted, never multiplied), with why its confidence is below 1 and the cited value to open first |
| `/cases/<id>/ribbon` | alignment ribbon: TCS segmentations, structures, curves, PVIs, the drawn FRL and the findings (one row per priority band, at the chainages their evidence carries) on one strip of DESIGN chainage, with a table view |
| `/cases/<id>/coverage` | documents, pages by class (no OCR: a page without text is listed, not guessed), sheets loaded vs profiled, quarantined tables, checks run, not-evaluable checks |
| `/cases/<id>/export.xlsx`, `/export.pdf` | findings in queue order, passing checks, not evaluable, every cited cell, coverage. The PDF is rendered with PyMuPDF's Story — no browser, no new dependency |

Narration (`app/observe/narrate.py`) is a deterministic template paragraph on the finding page and in
the PDF; `PRAMAAN_NARRATION=0` switches it off. It is presentation only, and the acceptance tests prove
the observations are byte-identical with it on or off. Determinism: re-running every check leaves the
observation rows byte-identical, and two independent uploads of the same file agree once document ids
are mapped to filenames.

Tests (the acceptance tests skip themselves when `samples/` is absent):

```
.venv\Scripts\python -m pytest -s tests/test_day1_acceptance.py tests/test_day2_acceptance.py tests/test_day3_acceptance.py tests/test_day4_acceptance.py tests/test_day5_acceptance.py tests/test_day6_acceptance.py
.venv\Scripts\python -m pytest
```

Data lives in `data/` (gitignored); override with `PRAMAAN_DATA` / `PRAMAAN_DB`.

## Day 10 — the seven screens

```
.venv\Scripts\uvicorn app.main:app          # http://127.0.0.1:8000
```

No npm and no build step: Jinja2 templates, HTMX (`app/web/static/vendor/htmx.min.js`, 2.0.4) and PDF.js
(`app/web/static/vendor/pdfjs/`, 6.3.289) are served as static files. Every figure on every screen is read from
the case database; `app/web/screens.py` holds the read models.

| # | Screen | Route |
|---|---|---|
| 1 | Upload — drop the DPR folder; it becomes a case and the pipeline starts in the background | `/` |
| 2 | Progress — pages, sheets, tables, assertions, counted live (page by page inside each PDF) | `/cases/<id>/progress` |
| 3 | Coverage — what was read and what was not, shown before any finding | `/cases/<id>/coverage` |
| 4 | Self-check — the P- and RL-family passing checks, each with its count | `/cases/<id>/self-check` |
| 5 | Findings — verify-first order; severity, confidence and review state in separate columns; filters | `/cases/<id>/findings` |
| 6 | Evidence viewer — claim on the left; the PDF page (PDF.js, bbox boxed) or the Excel cell (grid) on the right; Accept / Reject / Ask consultant | `/cases/<id>/findings/<obs_id>` |
| 7 | Export — PDF report and XLSX, both with severity, clause, action and the officer's decision | `/cases/<id>/export` |

Demo views: `/cases/<id>/ribbon` (three TCS segmentations, DEMO 2), `/cases/<id>/profile` (DEMO 1),
`/cases/<id>/superelevation` (DEMO 3). In the evidence viewer: <kbd>J</kbd>/<kbd>K</kbd> next/previous finding,
<kbd>[</kbd>/<kbd>]</kbd> step through the cited values, <kbd>A</kbd>/<kbd>R</kbd>/<kbd>C</kbd> decide, <kbd>B</kbd> back to the
box, <kbd>F</kbd> whole page. Decisions are stored in `reviews`, apart from `observations`, so a re-run keeps them.

## Mutation testing — 30 value + 15 format mutations, two suites

```
.venv\Scripts\python -m harness.mutate.overnight                      # A1: 30 value mutations, ~2-3 h
.venv\Scripts\python -m harness.mutate.overnight --catalogue format  # A2: 15 format mutations, ~30 min
.venv\Scripts\python -m harness.mutate.overnight --report-only
```

Thirty defects of ten kinds (`harness/mutate/catalogue30.py`), each aimed at a check that exists: MCW VOL
quantity +5 %, a Schedule B chainage shifted 10 m, a Curve Report radius below R_min, superelevation 9 % on a
drawing, a `Mes-MCW(RE)` TCS length, a span total, an RA rate, a design speed on a drawing, a Schedule D IRC
code, and a wrong unit label corrected (T-07 in reverse).

A2 adds fifteen format mutations: the same kind of value change written the way real documents make it hard
to read (a number over two lines, a footnote mark, `Rs.`, a decimal comma, a merged cell, a renamed header, a row
on a continuation page …). A2 is the test of the reader; a catch there must cite the new value. First A2 run: 6/15, extraction debt 20 percentage points.
Each miss was traced to the reader code that dropped it and fixed there; after the fixes: A1 30/30, A2 15/15,
B 45/45 (docs/MUTATION.md, with the caveat that A2 is now measured on the cases the fixes came from).

A2-fresh is the generalisation test: fifteen new formats none of the A2 fixes were built from (non-breaking
spaces, two values in one cell, a two-row header, columns reordered, a footer row, a table printed twice, a
bracketed negative, a unit in its own cell, 'Km 120.210', a label–value gap on a drawing, a renamed sheet, a
merged cell mid-row, italics, an extra empty column, a changed date format), measured before any reader change:
**A2-fresh 9/15, true extraction debt (15 − 9)/15 = 40 %**. Five were lost by the reader (Y02, Y09, Y10, Y11,
Y15); one (Y07) is missed by the logic suite too. Four were traced and fixed in the reader — From/To stacked in one
cell, a drawing label and value set apart, a renamed sheet found by its headers, day-first dates in figures — and
the samples still give the same report (0 observations moved). Run again: **13/15**. The two left are defects of the
mutations themselves (Y09 overprints the next cell; Y07 changes a value its check does not print) and stay counted
as misses. 9/15 is the generalisation score; 13/15, like A2's 15/15, is a floor on cases now seen.

```
.venv\Scripts\python -m harness.mutate.overnight --catalogue fresh   # A2-fresh: 15 new formats, ~1.5 h
```

All 60 findings were adjudicated by hand against the source documents (docs/ADJUDICATION.md,
`out/adjudication.csv`): 52 TRUE, 5 FALSE, 3 UNRESOLVED — **precision 52/57 = 91.2 %, unresolved 3/60 = 5.0 %**.
The five FALSE (I-10, I-19, R-02, R-03, T-02) were fixed in the checks; the case now reports 55 findings.
`tests/test_empty_input.py` keeps every check from passing on data it does not have.

- **Suite A — end to end:** `samples/` is copied to a temporary folder, the one file is mutated in the copy,
  and the whole pipeline runs from an empty database (`app.cli ingest` of all 15 documents, then `report`).
  `samples/` is only read; its SHA-256 digests are compared before and after.
- **Suite B — logic only:** the same change is written into the assertion layer of the baseline database,
  extraction bypassed, and every check runs.

The two scores are reported separately in [`docs/MUTATION.md`](docs/MUTATION.md); their gap is the extraction
debt. PDF rewrites are verified by re-extraction before a run counts, and three null controls round-trip a
workbook, a PDF table span and a rotated drawing span with no change.
