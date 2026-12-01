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

Tests (the acceptance tests skip themselves when `samples/` is absent):

```
.venv\Scripts\python -m pytest -s tests/test_day1_acceptance.py tests/test_day2_acceptance.py
.venv\Scripts\python -m pytest
```

Data lives in `data/` (gitignored); override with `PRAMAAN_DATA` / `PRAMAAN_DB`.
