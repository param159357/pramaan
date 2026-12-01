# PRAMAAN — Test and Result Analysis Protocol

**Purpose.** Decide, with evidence, whether the system actually works — before the video is
recorded. Not "does it run". **Does it produce the right answers, and can we prove the answers are
not noise.**

The sample package is an **answer sheet**: 47 checks have known outputs (§6 of the build plan).
34 must FIND something specific. 13 must PASS cleanly. A system that finds 34 things but also
invents 60 more has failed, and only adjudication reveals that.

---

## 1. The five layers, in order

Run them in this order. Each one is cheap and each one can save the next one's time.

| # | Layer | Answers | Time |
|---|---|---|---|
| 1 | **Unit** | Do the primitives behave? chainage, datum, provenance | seconds |
| 2 | **Gate** | Does each of the 47 checks produce its expected output? | ~minutes |
| 3 | **Determinism** | Same input twice → identical findings? | 2 runs |
| 4 | **Mutation** | Would it catch an error it has never seen? | ~30 min |
| 5 | **Adjudication** | Is every finding it reports actually true? | **1–2 hours, by hand** |

**Layer 5 is the one that decides the score and the one every other team will skip.**

---

## 2. Layer 1 — Unit tests

`tests/test_primitives.py`

```python
# chainage normalisation — must never guess
assert ch("12+500")    == 12500.0
assert ch("12+500.00") == 12500.0
assert ch("km 12.500") == 12500.0
assert ch("Ch.12/500") == 12500.0
assert ch("garbage")   is None

# datum — must raise, never silently pass through
assert to_design(118745, "EXISTING") == 116670      # +2,075
assert to_design(175100, "EXISTING") == 172900      # +2,200
with pytest.raises(DatumUnknown): to_design(500, "EXISTING", project="unseeded")

# provenance — zero tolerance
assert db.scalar("SELECT COUNT(*) FROM assertions WHERE doc IS NULL "
                 "OR page IS NULL OR extractor IS NULL OR confidence IS NULL") == 0

# the broken sheet must stay broken
assert len(codes_in_sheet("TCS Schedule")) == 8      # 19 means the wrong sheet
assert len(codes_in_issued_tcs_schedule_pdf())  == 19
```

**Regression tests for the three Phase 0 false positives.** These are not optional — each one is a
bug that was actually written, and each has a one-line test:

```python
# FP-1: column-numbering rows read as data
#   a quantity x rate check reported 4 mismatches; all were header rows '1 | 2 | 3 ... 8'
assert "quarantined" in table_status("RECAP", row=header_row_index)
assert count_findings("P-09") == 0          # expected: 128 rows, zero errors

# FP-2: a value with no column identity
#   a vertical-clearance check reported 68 'violations' in Schedule B; all were culvert diameters
assert count_findings("vertical_clearance", doc="Schedule_B") == 0

# FN-3: the span parser that skipped the one wrong row
#   '3 x 35.35' on a single line was missed -- and that was the row that was wrong
assert find_finding("I-10") is not None     # 106.05 vs printed 106.06
```

> FN-3 is the most instructive test in the suite. A logic-only test would have scored that parser
> 100%. Only running it on the real page exposed it.

---

## 3. Layer 2 — The gate run

**One command, from upload, on an empty database.** If the numbers only appear when the DB is
pre-seeded, there is no pipeline — there is a screenshot.

```bash
rm -f data/pramaan.db
python -m app.cli init-db
python -m app.cli ingest samples/        --case NH753B
python -m app.cli validate               --case NH753B
python -m app.cli report                 --case NH753B --out out/gate_run_1.json
python -m app.cli gate                   --case NH753B --expected docs/EXPECTED.yaml
```

`docs/EXPECTED.yaml` holds the answer sheet — every ID from §6 of the build plan with its expected
value. The `gate` command prints one line per check:

```
R-01  FIND  expect 126/126 agree, 0/127 shared   got 126/126, 0/127        PASS
R-13  FIND  expect 54187.45 vs 56230, 12 of 19   got 54187.45 vs 56230, 12 PASS
P-01  PASS  expect 2643 stations, max 3 mm       got 2643, max 3 mm        PASS
T-03  FIND  expect 5 stretches, 2967 m           got 4 stretches, 2310 m   FAIL
...
SUMMARY  FIND 31/34   PASS 13/13   total 44/47
```

**Thresholds.**

| Result | Meaning | Action |
|---|---|---|
| P-xx fails | **Stop everything.** A passing check failing means the extractors are wrong, and every finding is now suspect. | Fix before anything else. |
| ≥ 30 of 34 FIND | Good. The missing ones are named as limitations. | Proceed. |
| 25–29 of 34 | Usable. Demo the three DEMOs plus whatever passes. | Proceed, narrow the claims. |
| < 25 of 34 | The check library is not real yet. | Cut checks rather than ship broken ones. |

**A check that is not implemented must report `NOT_IMPLEMENTED`, never `PASS`.** Silence that reads
as success is the one failure mode that cannot be recovered from in front of a judge.

---

## 4. Layer 3 — Determinism

```bash
python -m app.cli report --case NH753B --out out/run_a.json
rm -f data/pramaan.db && python -m app.cli init-db
python -m app.cli ingest samples/ --case NH753B && python -m app.cli validate --case NH753B
python -m app.cli report --case NH753B --out out/run_b.json
diff <(jq -S . out/run_a.json) <(jq -S . out/run_b.json) && echo "DETERMINISTIC"
```

Normalise out timestamps, run ids and absolute paths before the diff. Any other difference is a bug.

**Narration-off equivalence.** With the LLM layer disabled, the findings must be byte-identical —
only the prose disappears. This is the proof that the language model cannot invent a number, and it
is worth twenty seconds of the video.

```bash
PRAMAAN_LLM=off python -m app.cli report --case NH753B --out out/run_c.json
# compare findings arrays only, ignoring the 'explanation' field
```

---

## 5. Layer 4 — Mutation testing, two suites reported separately

The point is not the score. The point is **the gap between the two scores**, which is the honest
measure of how much the extractors are costing.

**Suite A — end-to-end.** Mutate the *source file*, re-ingest from scratch, see if the finding
appears. This is the real test.

```
seed a known-good value -> change it in the xlsx/pdf -> full pipeline -> was it caught?
```

Mutations to inject (30 is enough):
- a quantity changed by 5% in `MCW VOL`
- a chainage shifted by 10 m in Schedule B
- a radius reduced below R_min in the curve report
- a superelevation set to 9%
- a TCS code length changed in `Mes-MCW(RE)`
- a span total made arithmetically wrong
- a rate changed in `RA`
- a design speed changed on a drawing

**Suite B — logic only.** Inject the mutation as an *assertion*, bypassing extraction. Tests the
rule engine alone.

```
METRICS.md must report:
  Suite A (end-to-end)  detected 24 / 30   =  80.0%
  Suite B (logic only)  detected 29 / 30   =  96.7%
  EXTRACTION DEBT       16.7 percentage points
```

> Reporting one number would be dishonest. Suite B alone flatters the system; Suite A alone hides
> which layer is weak. The gap names the work that remains, and naming it is worth more marks than
> hiding it.

---

## 6. Layer 5 — Adjudication (the one that matters)

Export every finding the system reports. Open each one. Go to the cited page and cell. Write a
verdict. **No exceptions, no sampling if the count is under 100.**

```bash
python -m app.cli export-findings --case NH753B --out out/adjudication.csv
```

| column | meaning |
|---|---|
| `finding_id` | system's id |
| `check_id` | R-01, I-07, T-03 … |
| `claim` | what it asserts |
| `doc / page / cell / bbox` | where it says the evidence is |
| **`verdict`** | **TRUE / FALSE / UNRESOLVED** ← filled by hand |
| **`reason`** | one line, mandatory on FALSE and UNRESOLVED |

**Verdict rules — be strict, because the judge will be.**

- **TRUE** — the cited location contains what the finding claims, and the claim is a real
  discrepancy. Not "the number is odd". A real discrepancy.
- **FALSE** — the evidence is not there, is misread, or the discrepancy has an obvious innocent
  explanation the system should have known. *A header row read as data is FALSE. A culvert diameter
  read as a clearance is FALSE.*
- **UNRESOLVED** — the evidence is there but whether it is an error needs the consultant.
  **R-13's 2,042.55 m belongs here** — it may be legitimate structure deduction. So does the
  superelevation group in R-12/T-04.

**UNRESOLVED is not a failure.** An appraisal tool that separates "this is wrong" from "this needs
an answer" is more useful than one that shouts about everything. But it must be a **separate
column in the metrics**, never folded into precision.

### The numbers that come out of this

```
precision        = TRUE / (TRUE + FALSE)
unresolved rate  = UNRESOLVED / all findings
recall (partial) = TRUE findings matching the 34 known / 34
```

| Precision | Verdict |
|---|---|
| ≥ 0.90 | Lead the video with it. |
| 0.75–0.90 | Acceptable. Show it, state it, show the queue that puts low-confidence findings last. |
| < 0.75 | **Do not report an aggregate number.** Ship only the checks that adjudicated clean, and say the rest are in development. |

> **Never claim a precision figure that has not been adjudicated by hand.** An invented metric is
> the fastest way to lose a technical panel, and an engineer on the jury will test one finding.

---

## 7. What `docs/METRICS.md` must contain

Generated by the run, not written by hand. Every number traceable to a command.

1. **Run provenance** — commit hash, UTC timestamp, SHA-256 of each input file, wall-clock duration
2. **Coverage** — pages processed / total (the 1 page of 650 with no text layer named explicitly),
   sheets profiled / quarantined, assertions created, **% with full provenance (must be 100%)**
3. **Entity resolution** — counts per tier T1 / T2 / T3 / T4, and precision on a 30-entity hand
   check. T4 never auto-compared — assert this in code, not in prose.
4. **The answer sheet** — all 47 checks, expected vs actual, with `NOT_IMPLEMENTED` where true
5. **Determinism** — two runs, diff empty; narration-off equivalence, diff empty
6. **Mutation** — both suites, separately, with the gap named
7. **Adjudication** — precision, unresolved rate, and the full CSV committed
8. **Known limitations** — the honest list, including the earthwork correlation (+0.46 / +0.47 /
   +0.51), the 26 unmatched HIP blocks, and R-13's unestablished explanation

---

## 8. Order of work tonight

1. Layer 1 and the three regression tests — **30 minutes**
2. Layer 2 gate run from an empty DB — **30 minutes.** If a P-xx check fails, stop and fix.
3. Layer 3 determinism — **15 minutes**
4. Layer 5 adjudication — **1–2 hours.** Do this before Layer 4. Knowing which findings are real
   changes what is worth mutating.
5. Layer 4 mutation — **1 hour**, can run unattended
6. Generate `METRICS.md`, read it as a stranger would, and only then open the UI

**The UI is styled around the findings that survived adjudication.** Designing screens for findings
that turn out to be false is the one way to waste the remaining days.
