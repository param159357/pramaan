# T-checks: what was verified before building (01 Dec 2026)

Everything here was read from the ingested page text in `data/pramaan.db`.

## Build status (same day, after verification)

| Answer sheet | Code check | Module | Result on the sample package |
|---|---|---|---|
| T-01 | T-01 | `app/validate/schedule_d.py` | FINDING, CRITICAL: SP:73 vs SP:84, both quotes, "Manual" used 13 times |
| T-02 | T-02 | `app/validate/schedule_d.py` | FINDING, MINOR: "few sections" vs 24,756 m = 44%; DPR "80–100" / "at least 80" |
| T-03 | T-03 | `app/validate/schedule_d.py` | FINDING, MAJOR: 5 stretches, 2,527 m, 9 curves; datum decided in code; caveat that every radius is ≥ 360 m |
| T-05 | — | removed | the VDF table is correct |
| T-06 | T-06 | `app/validate/template.py` | FINDING, MAJOR: Pavement p23 "Ch. 180+000 to Ch. 265+500" (taken out of TPL-01) |
| T-07 | T-07 | `app/validate/units.py` | FINDING, MINOR: Acs mm3, I mm2, K-value MPa; values recomputed from the bar diameter |
| T-08 | T-08 | `app/validate/schedule_d.py` | **PASS**: 7 of 8 declared; 159+670 is designed at 100 km/h |
| T-09 | T-09 | `app/validate/errors.py` | FINDING ×2: Curve Report 52 (MINOR); Cost Estimate 1,321, 303 of them in Quantity/Amount columns (MAJOR) |
| P-14 | P-16 | `app/validate/divided.py` | PASS: p36 7,840 mm, p37 4,279 mm, only at the flyovers 121+325 (LHS) and 149+000 (RHS) |

Every finding now carries `severity`, `code_clause` and `suggested_action` (`app/observe/guidance.py`).
Logic tests: `tests/test_technical.py`.

### Side discoveries, not built
- **Schedule B contradicts itself on TCS-13A**: §2.10 and the TCS Schedule give 148+500–149+560, but the §5.4 pavement table gives 148+250–149+560. The drawn divided band starts at about 148+300, which fits §5.4.
- **Abs-SR(Wid) in the Cost Estimate is titled for another project** ("Pipli – Bhavnagar … six laning … Gujarat"). TPL-01 does not read workbooks, so nothing reports it yet.
- **Pavement p31 and the DPR disagree on which side gets rigid pavement.** Pavement p31 puts it on the RHS at 120+620 and the LHS at 148+500. The DPR builds the flyovers on the LHS (121+325) and the RHS (149+000). That would make the rigid pavement the at-grade side, which may be intended. It is not established either way.

## T-01: confirmed
- Schedule D p1, clause 2(a): "Manual of Specifications and Standards for Two Laning with Paved Shoulder … IRC: SP: 73 - 2018 referred to herein as the manual."
- Schedule D p2, Annexure-I §1 and item (a): "IRC:SP:84-2019 … (Referred to as "Manuals" in this Schedule)" and "(IRC: SP:84-2019), referred to as Manual."
- Supporting context: the project is 2-lane → 4-lane (title block on every page). Schedule B cites IRC:SP:84-2019 throughout, and DPR p27 also cites SP:84.

## T-02: statements found (the check still has to be built)
| Source | Statement |
|---|---|
| Schedule B p4 §2.2 | 100 kmph, "except at locations where the design speed is restricted … indicated in Schedule-D" |
| Schedule D p4 §2(i) | "restricted at 80 kmph in few sections" |
| Schedule D p4 §2(iii) | "Vertical profile … design speed of at least 80 kmph" |
| Schedule D p11 Annex-II | 14 sections, 24,760 m printed (24,756 m when the rows are added up) = **44% of 56,230 m** |
| DPR p26 salient features | "Design Speed 80-100 kmph" |
| DPR p27, p57 | "at least 80 kmph" |
| Curve Report | 59 of 100 curves at 80 km/h |
| PATSC, Pavement, Traffic | no design-speed statement |

The defensible finding is that the Schedule D body says "few sections" while its own annexure covers 44% of the length. Schedule B's 100 km/h baseline and the DPR's "at least 80" wording also differ. Proposed severity: MINOR, impact CONTRACTUAL.

## T-03: datum confirmed DESIGN, and the old number does not hold
- **The table uses DESIGN chainage.** Read as design chainage, 50 of the 59 curves at 80 km/h fall inside a declared section and **0** of the 41 curves at 100 km/h overlap one. Read as existing chainage (shifted −2,075 m), only 29 of the 59 fall inside and 16 curves at 100 km/h fall inside. The page header also says "Design Ch.".
- **9 curves at 80 km/h fall outside every declared section. They form 5 stretches** (measured from the start of the first curve to the end of the last):
  1. 126+854.07 – 127+019.02 (curve 40, R 1000): 164.95 m
  2. 132+106.92 – 132+379.09 (curve 64, R 1200): 272.17 m (same curve as I-14)
  3. 150+843.29 – 152+090.46 (curves 126, 128, 130): 1,247.17 m. This stretch runs up to declared section 10, which starts at 152+103.
  4. 158+952.97 – 159+278.62 (curves 154, 156): 325.65 m
  5. 164+398.28 – 164+915.26 (curves 174, 176): 516.98 m
- **Total: 2,526.92 m, not 2,967 m.** "5 stretches" is confirmed. The length counts curve extents only, so it is a lower bound. The new figure has not yet been cross-checked against the drawing HIP V values.

## T-08: the "not declared" claim is literally true, but the finding would be FALSE
- Source: Schedule B p5 §2.3.1 lists 8 "Sharp Curve" improvements, each "with design speed of at least 80 kmph".
- 7 of the 8 lie inside declared Schedule D sections (rows 2, 5, 6, 8, 8, 8, 8).
- 159+670 – 159+830 lies outside every declared section. **However**, the alignment curve there (curve 158, 159+627 – 159+803) is designed at **100 km/h with R = 400 m, above the 360 m minimum**. Schedule D only has to declare sections below 100 km/h, so no deviation was needed.
- Following the adjudication rule ("an obvious innocent explanation the system should have known"), T-08 should be built as a check that **passes, with a note**, not as a FIND. EXPECTED.yaml needs updating to match.

## T-07: rows found
| Pavement report page | Row | Printed unit | Correct unit for the quantity |
|---|---|---|---|
| 58, 87 | Cross Sectional Area of Tie Bar Acs 113.097 | mm3 | mm² |
| 55, 56, 84, 85 | Moment of Inertia of Dowel Bar I 51471.85 | mm2 | mm⁴ |
| 53, 82 | K Value of Sub grade 55 / K Value of Subbase 300 | MPa | MPa/m (the same report writes 55.0 MPa/m on p40 and p46) |

This matches the plan's "I in mm², Acs in mm³, k in MPa". Lines in the correct form (As mm2/m, k MPa/m, density N/m3, unit weight kN/m3) must not be flagged.

## T-06, T-09, P-14, and the new fields: not started
- T-06: move "Ch. 180+000 to Ch. 265+500" (Pavement p23) from TPL-01 into its own T-06 check, in the technical family.
- T-09: count #N/A and #VALUE! cells across the whole workbook. Count not yet taken.
- P-14: divided-carriageway divergence (p6, 7, 36, 37) should line up with the flyovers at 121+325 and 149+000.
- New fields: `severity` (CRITICAL/MAJOR/MINOR/ADVISORY), `code_clause` and `suggested_action` go on `Observation` and on the `observations` table. A migration is needed in `app/db.py` MIGRATIONS, plus updates to `run.py` COLS and the CSV/XLSX exports.
- T-05: drop it. Remove it from EXPECTED.yaml.
