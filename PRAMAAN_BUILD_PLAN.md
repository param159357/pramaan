# PRAMAAN — Build Plan v2

**Project Report Appraisal, Measurement, Audit & Analysis**
NHAI Innovation Hackathon 8.0 · Submission **07 Dec 2026, 11:00 AM** · **6 days from 01 Dec**

> **This version supersedes v1.** Phase 0 is complete. Every extraction method below has been run
> against the actual NHAI sample material and the output verified. Nothing here is assumed.
> Read `docs/PHASE0_AUDIT.md` first — it is the evidence base for every decision in this plan.

---

## 0. What changed after reading the data

| v1 assumed | The data says | Consequence |
|---|---|---|
| OCR on the critical path | **1 page of 650** has no text layer and is image-dominated (full page-by-page scan, not sampled) | **OCR deleted.** That one page goes on the coverage screen. |
| PDF extraction is the hard part | The two densest sources are a 74-sheet workbook and vector CAD text | **xlsx reader first, drawing harvest second, PDF tables third.** |
| Drawings may be raster | 141 drawing pages, **every one vector**, 2,000–8,000 chars of live text each | Drawing intelligence is not a stretch goal. It is the core. |
| Tier A earthwork may be impossible | The data exists — 2,812 stations × 4 levels — but a trial reconciles **poorly** with the workbook (r = 0.51) | **Earthwork demoted to a stretch goal.** Day 5 now rests on an exact length reconciliation instead — see §8. |
| Geometric rules need pinning to code text | The curve report **states R_min and K_min per IRC alongside every curve** | The rule library can be validated against the consultant's own stated minimums. |
| We need to find checks | **36 findings and 27 passing checks already proven** by hand | We are building a system to reproduce known answers. That is a far easier engineering problem. |

**The strategic consequence:** this is no longer a research project. Every check has a known expected
output. Build to the answer sheet.

---

## 1. The three things that must be on screen on 7 December

Everything in this plan serves these three. If a day runs long, cut anything that does not.

### DEMO 1 — The vertical profile, re-derived
**Status: already proven. 2,643 stations, maximum error 3 mm.**

Read the 132 PVIs from the Vertical Curve Report (station, elevation, grade in, grade out, curve
length). Recompute the finished road level at every 20 m station across 56 km from the parabola
equations alone. Overlay it on the FRL printed on the Plan & Profile drawings.

| | |
|---|---|
| Stations compared | 2,643 |
| Mean absolute difference | **0.6 mm** |
| Maximum difference | **3 mm** |
| Stations differing by >5 mm | **0** |

This is PRAMAAN's whole thesis in one screen, and it **passes**. Two independent documents, one
re-derived from the other, agreeing to three millimetres across a 56 km highway. It proves the
method is sound before any finding is shown — which is what makes the findings credible.

Show it as a chart: recomputed profile and drawing profile overlaid, then the residual plot, flat
at ±3 mm.

### DEMO 2 — The cross-section schedule that nobody reconciled
**Status: proven. 0 of 127 shared boundaries.**

| | Schedule B §2.10 (contract) | TCS Schedule (02-09-2026) | Cost Estimate R4 sheet |
|---|---|---|---|
| Segments | 126 | 126 | 53 |
| Range | 116+670 → 172+900 | 116+670 → 172+900 | 136+100 → 170+823 |
| Coverage | 100% | 100% | **62%** |
| TCS codes | 19 | 19 | 8 |

**Schedule B and the issued TCS Schedule agree on 126 of 126 intervals with zero differences in the
TCS number assigned. The cost estimate sheet shares not one boundary point with either.**

All three are internally perfect — zero gaps, zero overlaps, every Length = To − From. Only a
cross-document model finds this.

### DEMO 3 — From a spreadsheet mismatch to a safety parameter
**Status: proven. The strongest finding in the audit.**

A four-step chain across four documents:

1. In `REF1`, **29 of 71 curves** carry a TCS assignment that disagrees with the issued TCS Schedule,
   and **22 more fail the lookup entirely (#N/A)** — yet are still assigned a paved width.
2. The `e%` sheet selects superelevation by paved width (9 m vs 10 m), which is derived from that TCS.
3. On the Plan & Profile and Road Furniture drawings, **the same radius at the same design speed
   receives different superelevation at different chainages**:

| Radius | Design speed | e% on the drawings |
|---|---|---|
| **230 m** | 80 km/h | **5.0%** at Ch 138+725 — but 7.0% at 139+865, 140+112, 143+840 |
| 250 m | 80 km/h | 7.0% at ten locations — **5.0%** at 141+968 and 143+250 |
| 301 m | 80 km/h | 5.0% at three — 7.0% at 125+198 |
| 350 m | 80 km/h | **5.0%** at 124+680 — 7.0% at three |

4. R = 230 m **is the absolute minimum radius for 80 km/h on this project.** The curve with the least
   geometric margin on the whole alignment receives the lower superelevation, while identical curves
   elsewhere receive the higher value.

A documentation inconsistency in sheet 30 of a 74-sheet workbook ends up on a construction drawing
as a safety-relevant design parameter. That is the sentence to say out loud.

---

## 2. Stack

Unchanged from v1 and now justified by the data: single Python process, no OCR, no broker, no
Postgres, no npm.

```
python 3.11+
fastapi, uvicorn[standard], jinja2, python-multipart
openpyxl          # the workbooks — no extraction layer needed at all
pymupdf           # vector text WITH coordinates: the whole drawing harvest
pdfplumber        # PDF tables (Schedules, TCS Schedule)
python-pptx       # PATSC presentation
rapidfuzz, pydantic
openpyxl + weasyprint/chrome   # exports
pytest
```

**No OCR dependency. No CV dependency.** State this in the submission — it is a feasibility argument,
not an omission.

Database: SQLite + JSON1, one file. Front end: Jinja2 + HTMX + PDF.js (vendored). Charts: a small
inline SVG renderer — the profile overlay is a line chart and a residual plot, nothing more.

---

## 3. Repository

```
pramaan/
  app/
    main.py  cli.py  config.py  db.py  models.py
    ingest/
      classify.py       # page class; expect ~100% digital on this corpus
      workbook.py       # xlsx: sheet profiling, header detection, quarantine
      pptx.py           # slide tables
    drawings/
      vector.py         # span harvest with bbox + direction
      profile_band.py   # THE profile extractor — see §5, verified on 83 pages
      hip.py            # HIP alignment blocks — verified on 141 pages
    model/
      normalise.py      # chainage, units, vocabulary
      identity.py       # project/alignment/section/type/interval/local_id
      resolve.py        # T1–T4
      store.py
    validate/
      specs.py  reconcile.py  intervals.py  completeness.py  arithmetic.py
      formula.py        # NEW: printed formula label vs computed value
      template.py       # NEW: residual text from another project
    quantity/
      derive.py  rates.py  exposure.py
    rules/
      registry.py  geometric.py  tests_data.py
    observe/
      priority.py  confidence.py  bundle.py  narrate.py
    web/routes/  web/templates/  web/static/
    export/
  harness/mutate/       # e2e.py  logic.py  catalogue.py  score.py
  tests/
  docs/                 # PHASE0_AUDIT.md lives here
  samples/              # GITIGNORED
  README.md
```

---

## 4. Data model

Unchanged in shape from v1; the identity is now confirmed necessary by the data (the project runs
**two chainage systems**, existing and design, offset by ~2,075–2,200 m — see §7).

```sql
CREATE TABLE assertions (
  assertion_id TEXT PRIMARY KEY, case_id TEXT,
  entity_key TEXT,            -- project/alignment/section/type/CH-xxxxx
  entity_type TEXT, alignment TEXT DEFAULT 'MAIN', section TEXT,
  datum TEXT,                 -- 'DESIGN' | 'EXISTING'   <-- required on this project
  ch_from_m INTEGER, ch_to_m INTEGER,
  attribute TEXT, value_raw TEXT, value_norm TEXT, unit TEXT,
  doc_id TEXT, page_no INTEGER, sheet TEXT, cell TEXT,
  table_id TEXT, row_no INTEGER, bbox TEXT,
  extractor TEXT, confidence REAL
);
CREATE TABLE datum_map (case_id TEXT, from_datum TEXT, to_datum TEXT,
                        anchor_from INTEGER, anchor_to INTEGER, source TEXT);
```

Known anchors to seed `datum_map` on day one:

```
existing 118+745 = design 116+670      (offset +2,075 m)   DPR §1, Table 2-2
existing 175+100 = design 172+900      (offset +2,200 m)   DPR §1
existing + reverse = 90,000 constant                        Cost Estimate 'Minor Bridge', 15/15 rows
design   + reverse = 86,758 constant                        Cost Estimate 'Minor Bridge', 15/15 rows
```

---

## 5. The extractors, as verified

Every snippet below was run against the real files and the output checked. Copy them.

### 5.1 Workbook — no extraction layer

`openpyxl` read-only. Profile every sheet, detect `Abs-*`/`Mes-*` pairs, find header rows by
matching a controlled vocabulary, **quarantine any table whose header count does not reconcile with
its data rows.** That rule exists because the first pass of the quantity × rate check returned four
false positives, all of them column-numbering rows (`1 | 2 | 3 … 8`) read as data.

Key sheets and what they hold:

| Sheet | Rows | Content |
|---|---:|---|
| `MCW VOL` | 5,622 | chainage every 10 m, cut area, cut volume, fill column, cumulative |
| `TCS Schedule` | 53 | the segmentation that reconciles with nothing (DEMO 2) |
| `RA` | 172 | item code → rate. **The only rate source. Never introduce an external rate.** |
| `RECAP (HAM)` / `(EPC)` | 63 / 59 | the cost build-up, and the broken formula label |
| `Minor Bridge`, `Culvert`, `Grade Separator`… | — | structure schedules |
| `Abs-*` (18 sheets) | — | abstracts with quantity, rate, amount |
| `Mes-*` (~20 sheets) | — | measurement working — **the Tier A comparison target** |

### 5.2 Vector drawing text — the harvest that makes this project possible

```python
import pymupdf
def spans(page):
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            d = (round(l["dir"][0], 1), round(l["dir"][1], 1))   # (1,0) horizontal, (0,1) rotated
            for s in l["spans"]:
                t = s["text"].strip()
                if t:
                    yield dict(text=t, bbox=s["bbox"], dir=d, size=s["size"])
```

**Direction matters.** On these A3 sheets the band labels are rotated `(0,1)` in the left margin
while the data values are horizontal `(1,0)`. Grouping naively by y finds nothing. This cost an hour
in Phase 0; do not repeat it.

### 5.3 HIP alignment blocks — verified on all 141 drawing pages

```python
HIP = re.compile(
    r"HIP CH\.\s*(\d{1,3})\+(\d{1,3}(?:\.\d+)?)\s*KM(.{0,400}?)"
    r"(?=HIP CH\.|PROPOSED|STA |$)", re.S)
# inside the block:  R = <m>   Lc = <m>   Ls1/Ls2 = <m|NR>   Δ = d° m' s"
#                    Design Speed (V) = <kmph>   e(%) = <pct|NC|NR>
#                    N = <northing>  E = <easting>
```

Yield: **98 distinct PI stations** from Road Furniture, **97** from Plan & Profile, **97 shared with
zero differences in radius, Ls1, design speed and superelevation.** Use that as a built-in
regression test for the extractor.

### 5.4 The profile band — the highest-value extractor in the system

The Plan & Profile renders the profile table with **chainage running down the page** and the bands as
**vertical columns**. Cluster horizontal spans by x, identify the chainage column by pattern density,
then read each level column at matching y.

```python
CH = re.compile(r"^(\d{3})[+ ](\d{3})$")
LV = re.compile(r"^\d{2,3}\.\d{2,3}$")

def profile_page(page):
    hv = [(s["bbox"][0], s["bbox"][1], s["text"].strip())
          for s in spans(page)
          if s["dir"] == (1.0, 0.0) and (CH.match(s["text"].strip()) or LV.match(s["text"].strip()))]
    cols = defaultdict(list)
    for x, y, t in hv:
        cols[round(x / 8) * 8].append((y, t))
    chcol = next(k for k, v in cols.items()
                 if len(v) >= 10 and sum(1 for _, t in v if CH.match(t)) > 0.8 * len(v))
    lvcols = sorted(k for k, v in cols.items()
                    if k != chcol and len(v) >= 10
                    and sum(1 for _, t in v if LV.match(t)) > 0.8 * len(v))
    for y, ch in sorted(cols[chcol]):
        row = {}
        for i, k in enumerate(lvcols):
            near = [(abs(yy - y), t) for yy, t in cols[k] if abs(yy - y) < 6 and LV.match(t)]
            if near:
                row[i] = float(min(near)[1])
        yield to_metres(ch), row
```

**Verified output: 2,812 stations at exactly 20 m spacing, 116+680 → 172+900, four level values
each — 11,248 readings.** Band labels on the sheet: CHAINAGE, FRL, EGL AT LHS(m), EGL AT RHS(m),
EGL AT 15 M FROM CL(LHS), EGL AT 15 M FROM CL(RHS), ELEVATION (%).

Identify the FRL column by smoothness: it is the only column that follows grades and parabolas.
Confirm it by re-deriving it from the VCR (DEMO 1) — the extractor validates itself.

### 5.5 Chainage normalisation

```python
CH_RE = re.compile(r'(?i)\b(?:ch\.?|km)?\s*(\d{1,3})\s*[+/]\s*(\d{1,3}(?:\.\d+)?)\b')
# handles 12+500 · 12+500.00 · km 12.500 · Ch.12/500 · and bare 5-6 digit metres
# returns None on failure. NEVER guess.
```

Every chainage carries a **datum** (`DESIGN` or `EXISTING`). Never compare across datums without
going through `datum_map`. On this project that single rule prevents a whole family of false
positives — see §7.

---

## 6. The check library, with expected results

This is the answer sheet. Each check has a known output on the sample package, so each is testable
the moment it is written.

### 6.1 Reconciliation — expected to FIND

| ID | Check | Expected |
|---|---|---|
| R-01 | TCS segmentation: Schedule B vs TCS Schedule vs cost estimate | 126/126 agree; 0/127 boundaries shared with the workbook |
| R-02 | Terrain class: DPR + Schedule D vs cost estimate | "Plain and Rolling" vs 53/53 "Plain" |
| R-03 | Minor bridge count across four sources | 26 / 26 / 30 / 15 |
| R-04 | Existing structures: Schedule A vs DPR | minor bridges 20 vs 21 |
| R-05 | Project extent | 172+900 vs 172+898 |
| R-06 | Cost: DPR Table 10-1 vs workbook RECAP | 3 sub-estimates differ, civil total Rs 7.28 lakh |
| R-07 | Survey chainage vs coordinate | TVC-2 stated 164+000, coordinate gives ~172+300 |
| R-08 | Axle load survey location | "near Netrang" vs "Ch 121+150 near Sagbara" |
| R-09 | LVUP chainage and skew: Schedule B vs DPR T6-11 | 136+310/136+305, 140+310/140+305, skew 20°/– |
| R-10 | Major bridge inside one schedule | 147+960 vs 147+970 |
| R-11 | Curve TCS assignment: REF1 vs TCS Schedule | 29 of 71 disagree |
| R-12 | Superelevation for identical radius and speed | 4 radius/speed groups inconsistent |
| R-13 | `Mes-MCW(RE)` TCS length table vs the issued TCS Schedule | 54,187.45 m vs 56,230 m; 12 of 19 codes differ, 7 exact |

### 6.2 Internal consistency — expected to FIND

| ID | Check | Expected |
|---|---|---|
| I-01 | Duplicate unlabelled totals in a sheet | `MCW VOL` cut 1,252,034.5 / 961,840.6; fill 1,731,082.9 / 2,067,173.75 → **Rs 6.23 Cr** |
| I-02 | Printed formula vs computed value | "(B+C+D+E)" gives 2,244.20 Cr, stated 1,252.58 Cr |
| I-03 | Same figure stated twice in one report | DPR 1,252.68 Cr vs 1,252.58 Cr |
| I-04 | Counts across tables of one report | box culverts 94 / 95 / 92 |
| I-05 | Derived quantities across sections | land 163.4213 Ha vs 137.2631 Ha; forest 80.6479 vs 60.0315 Ha |
| I-06 | Cross-reference resolution | Table 6-16: 6 chainages unmatched, 8 structures absent, serial 10 missing |
| I-07 | Corrupt column detection | `Fill Volume` sums to 4 bn; 158 consecutive identical values |
| I-08 | Column total vs row sum | Schedule D 24,760 vs 24,756; Schedule C trees 4,051 vs 4,050 |
| I-09 | Row self-consistency | Schedule B slip road rows: span 1,310 vs 1,060; total 450 vs 400 |
| I-10 | Span arithmetic | 3 × 35.35 = 106.05, printed 106.06 |
| I-11 | Duplicate section identifiers | (B), (C), (D) each used twice in RECAP |
| I-12 | BUC formula vs value | `H*K3*2` printed, `H*K3` computed |

### 6.3 Technical validation — expected to FIND

| ID | Check | Expected |
|---|---|---|
| T-01 | Governing manual named consistently | Schedule D body cites **IRC:SP:73 (two-laning)**; its annexure cites IRC:SP:84 (four-laning) |
| T-02 | Design speed across documents | 100 / 80 over 44% / 80–100 / "at least 80" |
| T-03 | Design speed on the alignment vs Schedule D | **5 stretches, 2,967 m** designed at 80 km/h and not declared |
| T-04 | Superelevation vs IRC and vs peers | §6.1 R-12; R=230 at the project minimum receives 5% |
| T-05 | VDF traceable to the axle load survey | 7.29 printed under "3-Axle"; 4.50 and 1.50 not surveyed |
| T-06 | Text references a chainage outside the project | "Ch. 180+000 to 265+500" |
| T-07 | Unit labels | I in mm², Acs in mm³, k in MPa |
| T-08 | Curve improvement vs deviation schedule | curve 159+670–159+830 not declared |
| T-09 | Live error cells | 52 (#N/A ×51, #VALUE! ×1) |

### 6.4 Must PASS — equally important

| ID | Check | Expected |
|---|---|---|
| P-01 | **Profile re-derived from the VCR vs the drawings** | **2,643 stations, max 3 mm** |
| P-02 | Horizontal curve R ≥ R_min | 100/100 pass |
| P-03 | Vertical curve K ≥ K_min | 65 crests + 65 sags, all pass |
| P-04 | Grade continuity | 131/131, zero breaks |
| P-05 | Drawing vs curve report: R and V | 72/72 exact |
| P-06 | Drawing vs drawing: HIP blocks | 97/97, zero differences |
| P-07 | Schedule B TCS vs issued TCS Schedule | 126/126 identical |
| P-08 | PATSC cost slides vs RECAP | all 17 line items + total exact |
| P-09 | Quantity × rate = amount | 128 rows, zero errors |
| P-10 | Signage subtotals | all 10 correct |
| P-11 | Chainage invariants | existing + reverse = 90,000 on 15/15 |
| P-12 | Alignment length from coordinates | 56,223 m vs 56,228 m chainage span (0.009%) |
| P-13 | Interval contiguity | 0 gaps / 0 overlaps in three independent schedules |

**Ship the passing checks in the demo.** They are the only evidence that the findings are not noise,
and no competing entry will show them.

---

## 7. Two things that would have produced false findings

Both are in the submission as design decisions, with the evidence.

**Dual chainage.** The survey tables quote **existing** chainage; the alignment, drawings and curve
report use **design** chainage. The offset is +2,050 to +2,240 m. Locating the eight survey
coordinates against the KMZ alignment reproduces that offset on six of them to within the expected
scatter. A system without a datum field would report eight false discrepancies of about 2 km each.
**PRAMAAN reports zero, and reports the two that genuinely do not fit** (TVC-2's 164+000, and
TVC-1's coordinate lying 1,218 m off any drawn linework).

**Chainage markers are not the centreline.** Marker-to-marker spacing in the KMZ scatters by up to
±14.8 m against a 100 m nominal, standard deviation 4.06 m — but the deviations sum to −4.8 m over
56 km. That is CAD block insertion points placed beside the alignment for legibility, not a chainage
error. A naive check would raise 159 findings. The correct output is **one observation that the
markers are offset, and a passing check on the total.**

---

## 8. Six-day plan

Each day ends with something runnable and a committed tag. Kill criteria are binding.

### Day 1 — Monday 01 Dec · skeleton, workbook, canonical model
- FastAPI app, SQLite schema, `init-db`, upload, case view.
- `app/ingest/workbook.py`: sheet profiling, header detection with quarantine, cell provenance.
- `app/model/`: chainage normalisation with **datum**, composite identity, `datum_map` seeded with
  the four anchors from §4, tiered resolution T1–T4.
- Load `TCS Schedule`, `MCW VOL`, `RA`, `RECAP (HAM)`, structure sheets into assertions.

**Done when:** the model explorer lists entities by chainage and shows every assertion with its
sheet and cell. **Kill:** if entity resolution precision is below ~90% on a 30-entity hand check,
drop to T1+T2 only.

### Day 2 — PDF tables, pptx, and the first findings
- `pdfplumber` dual-strategy table extraction for Schedule A/B/C/D and the TCS Schedule.
- `python-pptx` for the PATSC tables.
- `app/validate/`: attribute specs, the reconciliation sweep, interval and completeness checks,
  arithmetic, and the two new families — `formula.py` and `template.py`.
- Two-axis priority and confidence.

**Done when:** **R-01 (DEMO 2) and I-02 are on screen as real findings.** **Kill:** none. If the day
overruns, Day 3 is sacrificed.

### Day 3 — Drawing harvest
- `drawings/vector.py`, `drawings/hip.py`, `drawings/profile_band.py` exactly as §5.
- Evidence viewer: rendered page with a highlight box at the stored bbox.

**Done when:** 98 HIP blocks, 2,812 profile stations and the P-05/P-06 passing checks all reproduce
the Phase 0 numbers. **Kill:** if the profile extractor misbehaves, HIP blocks alone still carry
DEMO 3; the profile is Day 4's problem.

### Day 4 — The profile re-derivation and the rule library
- `rules/geometric.py`: the vertical profile reconstruction from the VCR (**DEMO 1**), R ≥ R_min,
  K ≥ K_min, gradient limits, superelevation vs IRC and vs peer curves at the same radius and speed.
- The rule library self-validates: the curve report states R_min and K_min per IRC next to every
  curve, so each rule is checked against the consultant's own stated minimum before it ships.
- Profile overlay chart and residual plot.

**Done when:** DEMO 1 renders and reproduces 2,643 stations at max 3 mm; DEMO 3's superelevation
table renders. **Kill:** none — these are the submission.

### Day 5 — Quantity engine

**Primary deliverable, and it is exact arithmetic — no geometric assumption at all.**

`Mes-MCW(RE)` is the measurement sheet that generates every carriageway quantity. It carries a
**TCS-code length table** which it reuses 11–13 times across 15 BOQ items. Compare that table with
the issued TCS Schedule:

| | Total length |
|---|---:|
| Issued TCS Schedule (126 segments) | **56,230 m** |
| `Mes-MCW(RE)` TCS length table | **54,187.45 m** |
| Shortfall | **−2,042.55 m** |

**12 of 19 TCS codes differ; 7 match to the metre.** Largest gaps: TCS-13A short by 620 m (440
against 1,060), TCS-4 by 307 m, TCS-1 by 294 m. Every difference is negative.

Build: read both tables, reconcile per code, show the per-code table, and price the reconciled
difference at the `RA` rate for each affected item.

> **State the likely innocent explanation before a judge does.** Structures — bridges, flyovers,
> underpasses — are normally deducted from carriageway length because they are priced separately,
> and the structure inventory on this project is roughly of this order. So the headline is *not*
> "2 km of missing road". The finding that survives that explanation is narrower and sharper:
> **seven codes carry no deduction at all while twelve are reduced.** A structure deduction should
> track chainage, not TCS code. That is the question to put to the consultant.

- Also ship I-01 — the two unreconciled earthwork totals in `MCW VOL`, priced at the `RA` rates to
  **Rs 6.23 Cr**. It needs no derivation: two cells, two rates.
- Rates from `RA` only.

**Stretch goal, only if the above is done by mid-afternoon:** Tier A cross-sectional area from FRL
and the three EGL readings.

> **Be honest about this in the documentation.** A Phase 0 trial computed cross-sectional areas three
> ways — level ground at the centre line, the mean of three readings, and a trapezoid across the
> 30 m spanned by the ±15 m readings. Correlation against the workbook's own areas was **+0.46,
> +0.47 and +0.51** respectively. The multi-point section barely beats the level-ground formula, so
> the ±15 m readings are **not** sufficient on their own to reproduce the consultant's earthwork.
> The likely reasons — varying formation width per TCS, cut-and-fill at the same station, structure
> and subgrade deductions — are listed, and the limitation is stated rather than hidden. This is why
> earthwork derivation is a stretch goal and not the Day 5 deliverable.

### Day 6 — Metrics, ribbon, verify-first queue, exports
- Mutation harness, **both suites**: E2E (mutate the source, regenerate, run from upload) and
  logic-only (inject assertions). Report separately; the gap is the extraction debt.
- Alignment ribbon, verify-first queue, coverage screen, PDF + XLSX export.
- Determinism test; narration-off equivalence test.

**Done when:** `docs/METRICS.md` is generated from a real run with both tables and a one-command
reproduction.

### Day 7 — Sunday 06 Dec · frozen
Documentation, concept note, **record the demonstration video**, two dry runs on a clean machine,
confirm `samples/` is absent from git history. **No new features.**

---

## 9. The video is the submission

The notice names no demo day, no venue, no shortlisting round — only a submission date. **The
"demonstration of the working prototype" is an artefact you send, not a performance you give.**
Treat the recording as a primary deliverable with a full day's budget, not a fallback.

### Seven minutes

| Time | Content |
|---|---|
| 0:00–0:30 | The thesis in one sentence: a DPR is one highway described many times over, so reconcile every document against a single chainage-indexed model. |
| 0:30–1:15 | Upload the package. Page classification completes: **650+ pages, zero scanned.** No OCR anywhere in the stack. |
| 1:15–2:15 | **DEMO 1.** The vertical profile re-derived from the curve report, overlaid on the drawings. 2,643 stations. Residual plot flat at ±3 mm. *"Before I show you a single defect, here is the method being checked against the consultant's own drawings across 56 kilometres."* |
| 2:15–3:30 | **DEMO 2.** The TCS reconciliation. Two contract documents agree 126 of 126. The cost estimate shares zero boundaries and covers 62%. All three internally perfect. |
| 3:30–5:00 | **DEMO 3.** The superelevation chain, four documents, ending on R = 230 m — the project's minimum radius — receiving 5% where its identical siblings receive 7%. |
| 5:00–5:45 | The quantity finding: two unreconciled earthwork totals, priced at the DPR's own rates — **Rs 6.23 Cr potential exposure pending reconciliation.** Say "reconciliation request, not a finding of excess" out loud. |
| 5:45–6:30 | The verify-first queue, the coverage screen, and **both** recall tables with the extraction-debt gap named. |
| 6:30–7:00 | The two false-finding traps PRAMAAN avoids (§7). Close on the rule library and the structured project record. |

Captions or a clear voiceover throughout. The panel reads; it does not ask questions.

---

## 10. How this reaches 90

| Criterion | Marks | What carries it |
|---|---:|---|
| **Innovation** | 30 | The quantity chain: a TCS mismatch found in the documents is then shown to propagate into the measurement sheet that generates every carriageway quantity (R-01 → R-13). Chainage as primary key with an explicit **datum** — proven necessary by a real 2.1 km dual-chainage system. Independent re-derivation of a 56 km design profile to 3 mm. Codes-as-Code validated against the consultant's own stated minimums. Two check families nobody else will have: **printed-formula-vs-computed-value** and **residual-template-text**, each of which found real defects here. |
| **Feasibility** | 30 | Every extractor in §5 already ran on the real material and its output is in `PHASE0_AUDIT.md`. No OCR, no CV, no broker. Two-command setup. Recall reported in two separate suites with a published catalogue and a one-command reproduction. The build is reproducing known answers, not searching for them. |
| **Scalability** | 20 | Coverage grows by declarative configuration — attribute specs, rules, document adapters. The datum map generalises to any project with station equations. Two institutional assets: a versioned rule library, and a structured chainage-indexed project record usable for supervision, as-built comparison and BIM/GIS. |
| **Presentation** | 20 | A 36-finding audit with 27 passing checks, produced before a line of code. A video built around a passing check first. A coverage screen. And the three extractor failures from Phase 0 documented as the evidence for the mitigations — including the one that **missed** the row that mattered. |

**The judgement behind this:** most entries will show what their system found. PRAMAAN opens by
showing the method being *checked* — 2,643 stations, 3 millimetres — and only then shows what it
found. An appraisal panel trusts a tool that proves itself before it accuses anyone.

*No one can predict a score. What this table claims is that each criterion has a concrete, already-
evidenced answer, which is the most any plan can offer.*

---

## 11. Non-negotiables

1. **`samples/` in `.gitignore` before the first commit.** Once a DPR file is in git history it does
   not come out. The notice restricts this material to the hackathon.
2. **One test above all others:** a `SAFETY_CRITICAL` finding at confidence 0.3 must still band as
   `CRITICAL`. Priority and confidence never multiply.
3. **The word "loss" appears nowhere.** Not in the UI, not in the export, not in the video. Variance
   is *potential financial exposure pending reconciliation*. Add a grep test.
4. **Rates come only from the `RA` sheet.** Never an external rate.
5. **No finding ships without its datum.** Every chainage states DESIGN or EXISTING.
6. **Day 7 is frozen.** Documentation and rehearsal only.

---

## 12. Things to verify if time allows

Honest gaps from Phase 0, listed so they are not discovered by a judge:

- **26 HIP blocks** on the drawings have no curve at that PI in the workbook within 3 m. Likely a PI
  definition difference for spiral-curve-spiral elements; not resolved.
- **R-13's explanation is not established.** The 2,042.55 m shortfall may be entirely legitimate
  structure deduction. Only the uneven pattern across codes is anomalous, and the finding must be
  worded to say exactly that.
- **The day-by-day estimates are judgement, not measurement.** Nobody has built this system before.
  Day 1 (workbook reader + canonical model + datum map + tiered resolution) is the most likely to
  overrun. If it does, cut T3/T4 resolution rather than moving the Day 2 deadline.
- The `Mes-*` measurement sheets (~20) were not read in full. They are the Tier A comparison target.
- Traffic and Pavement annexure count tables were sampled, not read line by line.
- TCS drawing sheets (20 pp) were classified but their dimensions were not harvested.
- Whether the superelevation differences in DEMO 3 have a design rationale — built-up section,
  structure, junction — is **not** established. The finding is worded as a reconciliation request and
  must stay that way.

---

*Build the thing that re-derives NHAI's own profile to three millimetres, then shows them what does
not reconcile. Everything else is decoration.*
