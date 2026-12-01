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

Tests (the acceptance tests skip themselves when `samples/` is absent):

```
.venv\Scripts\python -m pytest -s tests/test_day1_acceptance.py tests/test_day2_acceptance.py tests/test_day3_acceptance.py
.venv\Scripts\python -m pytest
```

Data lives in `data/` (gitignored); override with `PRAMAAN_DATA` / `PRAMAAN_DB`.
