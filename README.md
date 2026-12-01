# PRAMAAN

Project Report Appraisal, Measurement, Audit & Analysis — NHAI Innovation Hackathon 8.0.
Plan: `PRAMAAN_BUILD_PLAN.md`. Evidence base: `docs/PHASE0_AUDIT.md`.

`samples/` (the NHAI material) is gitignored and must never be committed.

## Setup

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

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

Tests (the acceptance tests skip themselves when `samples/` is absent):

```
.venv\Scripts\python -m pytest -s tests/test_day1_acceptance.py tests/test_day2_acceptance.py tests/test_day3_acceptance.py tests/test_day4_acceptance.py
.venv\Scripts\python -m pytest
```

Data lives in `data/` (gitignored); override with `PRAMAAN_DATA` / `PRAMAAN_DB`.
