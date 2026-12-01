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

Tests (the acceptance test skips itself when `samples/` is absent):

```
.venv\Scripts\python -m pytest -s tests/test_day1_acceptance.py
.venv\Scripts\python -m pytest
```

Data lives in `data/` (gitignored); override with `PRAMAAN_DATA` / `PRAMAAN_DB`.
