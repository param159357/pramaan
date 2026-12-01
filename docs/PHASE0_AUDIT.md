# PRAMAAN — Phase 0: Sample Data Audit

**Project:** NH-753B, GJ/MH Border – Sagbara – Dediapada – Netrang (HAM, Gujarat)
**Design chainage:** 116+670 – 172+900 · **Design length:** 56,228 / 56,230 m (see F-05)
**Civil cost:** Rs 790.08 Cr · **Project cost:** Rs 1,252.58 Cr (HAM)
**Consultant:** Geo Designs & Research (P) Ltd. with Sai Geotechnical Lab India
**Audited:** 01 Dec 2026

> Every item below is a **reconciliation request**, not a finding of error. Each requires confirmation
> against the governing document before it is raised as an observation. Several will have legitimate
> explanations that are simply not present in the material read.

---

## 1. What was read

| Source | Extent | Coverage |
|---|---|---|
| Cost Estimate Road works R4 | 74 sheets | ~25 sheets read in full |
| PATSC Presentation R02 | 39 slides | all text, key tables |
| DPR Main Report R1 | 77 pp | **full** |
| Schedule A (Site) | 19 pp | **full** |
| Schedule B (Development) | 61 pp | **full** |
| Schedule C (Project Facilities) | 24 pp | **full** |
| Schedule D (Specifications & Standards) | 12 pp | **full** |
| TCS Schedule | 5 pp | **full** |
| Pavement Design Report | 133 pp | main body full; annexure tables sampled |
| Traffic Survey Report | 158 pp | analytical sections full; count annexures sampled |
| TCS drawings | 20 pp | page classification only |
| Plan & Profile & Alignment Data | 625 MB | **not audited** |

**509 PDF pages plus two structured workbooks. Under 2% of pages are scanned.**

### What this changes in the build plan

| Planned assumption | Reality | Action |
|---|---|---|
| OCR on the critical path | <2% scanned | **Drop OCR entirely.** Saves a day. |
| PDF extraction is the main effort | Richest source is a 74-sheet workbook | **Build the xlsx reader first.** |
| Tier A earthwork may be impossible | `MCW VOL` has cut/fill areas at 10 m spacing | **Tier A is available.** |
| Drawings may be raster | TCS sheets 95% vector | Vector dimension harvest viable. |
| BOQ may be missing | `Abs-*`/`Mes-*` pairs plus an `RA` rate sheet | Quantity engine and exposure pricing viable. |

---

## 2. Findings

Grouped by the check family that found them. Priority and confidence are shown as the two
separate axes defined in the proposal.

### 2.1 Cross-document consistency

---

#### F-01 · The cost estimate is built on a cross-section schedule that two contract documents contradict
**Priority: Critical · Confidence: High**

| | Schedule B §2.10 (contract) | TCS Schedule (02-09-2026) | Cost Estimate R4, sheet `TCS Schedule` |
|---|---|---|---|
| Segments | 126 | 126 | 53 |
| Range | 116+670 → 172+900 | 116+670 → 172+900 | 136+100 → 170+823 |
| Covered length | 56,230 m (100%) | 56,230 m (100%) | 34,723 m (62%) |
| TCS codes used | TCS-1 … TCS-13B (19) | TCS-1 … TCS-13B (19) | TCS-1 … TCS-6, TCS-2A, "Retained" (8) |

**Schedule B and the issued TCS Schedule agree exactly — 126 of 126 intervals identical, zero
differences in the TCS number assigned. The cost estimate sheet shares 0 of 127 boundary points
with either.** All 54 of its boundaries lie inside the project range, so this is not a units, offset
or datum difference. At the same ground it assigns a different cross-section:

| Chainage | Schedule B / TCS Schedule | Cost Estimate sheet |
|---|---|---|
| 136+100 | 135+320–136+300 = **TCS-4** | 136+100–138+100 = **TCS-1** |
| 138+100 | 137+800–138+200 = **TCS-10** | 138+100–140+430 = **Retained** |
| 140+430 | 139+920–140+640 = **TCS-8B** | 140+430–141+380 = **TCS-1** |
| 141+380 | 141+310–141+590 = **TCS-5** | 141+380–141+600 = **TCS-2** |

Cross-section governs carriageway, shoulder and drain widths and pavement composition, so it drives
pavement and earthwork quantity. The workbook also holds a sheet named `Old TCS`, so the
`TCS Schedule` sheet may be a superseded revision retained in the file.

**All three sources are internally clean** — zero gaps, zero overlaps, and Length = (To − From) on
every row of each. The defect exists only *between* documents.

**Verify:** which TCS segmentation governs the R4 quantities, and whether `Mes-MCW(Wid)` and the
related measurement sheets were recomputed after Schedule B was issued.

---

#### F-02 · Terrain classified as Plain throughout the cost estimate; Plain and Rolling everywhere else
**Priority: Major · Confidence: High**

| Source | Statement |
|---|---|
| **Schedule D §2(i)** (contract) | *"As the highway section passes through **rolling terrain** in tribal and ecologically sensitive region, design speed is restricted at 80 kmph in few sections"* |
| DPR Table 2-2 | Terrain: **"Plain and Rolling"** |
| DPR §7.3 | *"The project highway passes through plain and rolling terrain."* |
| DPR §6.2 | *"project passes through rolling terrain, there are multiple sharp curves on the existing alignment"* |
| DPR §7.8.10 | *"erosion and landslide problems were observed in hilly areas in mountainous terrain"* |
| Cost Estimate `TCS Schedule` | **"Plain / Open Country" on all 53 of 53 segments** |

Terrain class governs ruling and limiting gradient, ruling minimum radius and design speed under
IRC:73, and it changes the upgradation thresholds in the DPR's own Table 6-4.

---

#### F-03 · Minor bridge count: four sources, three answers
**Priority: Major · Confidence: High**

| Source | Proposed minor bridges |
|---|---|
| PATSC PPT slides 19–20 | **26** |
| DPR Table 6-2 | **26** (incl. 01 existing at Dhamani Khadi) |
| DPR Table 14-1 | **26** |
| DPR Table 6-8 | **30** (04 retained + 19 reconstructed + 07 new) |
| Cost Estimate sheet `Minor Bridge` | **15** rows |

Table 6-8 is internally consistent (04+19+07 = 30) but disagrees with the other two DPR tables.
The workbook also holds `Minor Bridge (2)`, also 15 rows.

*Existing* minor bridges disagree too: **Schedule A para 10 says 20, DPR Table 2-2 says 21.**

---

#### F-04 · Grade separated structures: counts and sheet duplication
**Priority: Major · Confidence: Medium**

| Class | PATSC PPT | Cost Estimate |
|---|---:|---:|
| Grade separated | 33 (slides 21–23) | 35 (`Grade Separator`) + 3 (`Grade Seperator`) |

Two sheets differing only by a spelling error, both populated.

*Medium confidence: the sheets may cover only new construction. Confirm before raising.*

---

#### F-05 · Project extent and length stated several ways
**Priority: Minor · Confidence: High**

| Source | Value |
|---|---|
| Title blocks, Schedule A/B/C/D, TCS Schedule, PATSC slide 1 | 116+670 → **172+900** (56,230 m) |
| Schedule C road marking (MCW edge line) | 56,230 m |
| DPR Table 6-1, Table 6-2, §6.1 | 116+670 → **172+898** (56,228 m) |
| DPR Table 14-1, §13 | 56.23 km |
| DPR Table 2-2, Table 5-1 (existing) | 56.355 km (existing chainage 118+745 → 175+100) |

---

#### F-06 · Cost estimate figures differ between the DPR and the workbook
**Priority: Major · Confidence: High**

| Sub-estimate | DPR Table 10-1 | Cost Estimate RECAP | Difference |
|---|---:|---:|---:|
| 8 — Grade Separated Structure | 66,95,97,807 | 66,77,49,148 | **Rs 18.49 lakh** |
| 14 — Junction Development | 2,78,53,706 | 2,78,47,783 | Rs 5,923 |
| 17 — Bus Bay | 78,84,312 | 90,10,982 | **Rs 11.27 lakh** |
| **Total Civil Cost** | **790.15 Cr** | **790.08 Cr** | **Rs 7.28 lakh** |

The other 14 sub-estimates match exactly. **The PATSC presentation matches the workbook, not the
DPR** — all 17 line items and the total reconcile to the paisa with `RECAP (HAM)`.

---

#### F-07 · Traffic count location: one coordinate pair, three chainages
**Priority: Major · Confidence: High**

| Source | Second count location |
|---|---|
| Traffic Survey Report §4 | Ch. **172+300** (Near Netrang Chokdi) |
| Pavement Design §2 | Ch. **172+300** (Near Netrang chowkdi) |
| DPR Table 4-2 (ATCC) | Ch. **172+270** |
| DPR Table 4-1 (TVC-2) and §4.1 | Ch. **164+000** |

Latitude 21.628544, longitude 73.39128 is given for **both** TVC-2 (164+000) and ATCC-2 (172+270) —
one coordinate pair carrying two chainages **8,270 m apart**.

The first location is named inconsistently too: Ch. 137+800 is *"near Gangapur chowkdi"* in
Pavement §2 and Traffic p21, and *"(Near Sagbara)"* in Pavement Table 5-1 and Traffic Table 8-1.
Sagbara Chokdi is at Ch. 123+410 per DPR Table 4-1 — **14,390 m away**.

DPR Tables 4-2 and 4-3 also **swap the homogeneous-section labels**: Table 4-2 assigns ATCC-1 to
HS-1, Table 4-3 heads the same column "ATCC-01 (HS-02)".

---

#### F-08 · Axle load survey location contradicted
**Priority: Major · Confidence: High**

| Source | Location |
|---|---|
| Pavement Design §3 | *"The axle load survey for the present project was conducted **near Netrang**"*, 22 April 2026 |
| DPR §4.2 | *"Axle load surveys were conducted **Ch. 121+150 near Sagbara town**"* |

DPR Table 4-1 places the OD survey near Sagbara at 121+150 on 21-04-2026 and the OD near Netrang at
175+000 on 22-04-2026. The two reports place the single axle-load survey at **opposite ends of a
56 km corridor**. VDF, and therefore MSA and pavement thickness, derive from this survey.

---

#### F-09 · Underpass chainages and skew differ between the contract and the DPR
**Priority: Minor · Confidence: High**

| Structure | Schedule B §2.9.3 | DPR Table 6-11 |
|---|---|---|
| LVUP | 136+**310** | 136+**305** |
| LVUP | 140+**310** | 140+**305** |
| LVUP at 128+035 | skew **20°** | skew **–** (none) |

DPR Table 6-16 uses the Schedule B values, so Table 6-11 is the outlier. Skew angle governs the
clear span measured along the alignment (Schedule B note iii).

---

#### F-10 · A major bridge appears at two chainages inside one contract schedule
**Priority: Minor · Confidence: High**

Schedule B §7.1.x bridge list: Major Bridge at **147+960**.
Schedule B §7.3.2 Additional New Bridges: Major Bridge at **147+970**.
PATSC PPT slide 18: **147+970**.

---

### 2.2 Internal consistency within one document

---

#### F-11 · Two unreconciled earthwork totals in the same sheet
**Priority: Critical · Confidence: High**
**Source:** Cost Estimate R4, sheet `MCW VOL`, cols 12–13, rows 3–7

```
Total Cut    12,52,034.50 cum        Total Cut     9,61,840.60 cum
Total Fill   17,31,082.90 cum        Total Fill   20,67,173.75 cum
```

Both pairs sit adjacent and unlabelled. Difference: **cut 2,90,193.9 cum · fill 3,36,090.9 cum**.
Priced at the DPR's own rates from the `RA` sheet (excavation 42.48/cum, embankment borrow 148.77/cum):

| Component | Variance | Rate | Potential exposure |
|---|---:|---:|---:|
| Cut | 2,90,193.9 cum | 42.48 | Rs 1.23 Cr |
| Fill | 3,36,090.9 cum | 148.77 | Rs 5.00 Cr |
| | | **Total** | **Rs 6.23 Cr** |

The first pair reconciles with the columns in this sheet. The origin of the second is not stated.

---

#### F-12 · The stated formula for Total Project Cost does not produce the stated figure
**Priority: Major · Confidence: High**
**Source:** `RECAP (HAM)` r45, DPR Table 10-1, **and PATSC PPT slide 27 — the approval slide**

All three carry: **"Total Project Cost (B+C+D+E)"**

| Expression | Value |
|---|---:|
| B + C + D + E, as those sections are defined in the same sheet | **Rs 2,244.20 Cr** |
| B + (ii + iii + iv) + D + E | **Rs 1,252.58 Cr** ✓ |

Section (C) is itself defined as "Total Estimated Project Cost (A+ii+iii+iv)" = Rs 1,064.34 Cr, so it
already contains A. Adding B and C double-counts the civil cost.

**The total is internally coherent; the printed formula is wrong**, and it has propagated from the
workbook into the presentation placed before the appraisal committee, attached to the single
most-read number in the document.

Root cause: in `RECAP (HAM)` the identifiers **(B), (C) and (D) are each used twice** with different
meanings and different values, so any formula referencing them is ambiguous.

`RECAP (EPC)` carries the same label **"(B+C+D+E)"** although that sheet defines only (A) to (D) —
there is no section (E) in it. B+C+D reproduces its figure exactly.

---

#### F-13 · The DPR states its own project cost two ways
**Priority: Major · Confidence: High**

| Source | Total Project Cost |
|---|---:|
| DPR Table 10-1 | Rs 12,52,68,32,365 = **1,252.68 Cr** |
| DPR Table 14-1 (Salient Features) | **Rs 1,252.58 Cr** |
| Cost Estimate RECAP and PATSC slide 27 | **Rs 1,252.58 Cr** |

**Rs 10.22 lakh apart, inside one report.**

---

#### F-14 · Structure counts disagree across three tables of the DPR
**Priority: Major · Confidence: High**

| Item | Table 6-2 | Table 6-8 | Table 14-1 |
|---|---:|---:|---:|
| Major Bridges | 05 | 06 | 05 |
| **Minor Bridges** | **26** | **30** | **26** |
| VUP | 07 | 07 | 07 |
| LVUP | 12 | 12 | 12 |
| **PUP** | **12** | **11** | **12** |
| **Box Culverts** | **94** | **95** | **92** |
| Pipe Culverts | 22 | 22 | 22 |
| Flyovers | 02 | 02 | 02 |

Table 6-12 enumerates **12** PUP locations and Schedule B §2.9.5 also lists 12, so Table 6-8's 11 is
the outlier. Box culverts take **three different values in one report**. The major-bridge difference
is explained by Table 6-8 counting the retained structure; the others are not explained.

---

#### F-15 · Land acquisition stated two ways in the DPR
**Priority: Major · Confidence: High**

| Source | Additional land | Private land |
|---|---:|---:|
| DPR Table 6-2 | **163.4213 Ha** | 68.222 Ha |
| DPR §8.2 | **137.2631 Ha** | 70.0778 Ha |

**26.1582 Ha apart.** The §8.2 table is internally exact (259.9149 − 122.6518 = 137.2631; all four
taluka rows and all three columns sum correctly).

Forest land does not reconcile either: §7.8.2 states 45.2631 Ha of reserved forest and §7.8.7
states 35.3848 Ha of protected forest to be diverted — **80.6479 Ha** — against **60.0315 Ha** in the
§8.2 forest column. Reserved-forest *length* is 9.92 km in Table 2-2 and *"approx. 13 km"* in §7.8.2.

---

#### F-16 · Junctions below grade separated structures do not line up with the structures
**Priority: Major · Confidence: High**
**Source:** DPR Table 6-16 against Tables 6-9 / 6-10 / 6-11

- **6 of 19 chainages do not match any structure**: 121+350 vs flyover 121+325 (25 m); 124+440 vs
  LVUP 124+400 (40 m); 136+310 vs 136+305; 137+600 vs VUP 137+585 (15 m); 140+310 vs 140+305;
  162+940 vs VUP 162+950 (10 m).
- **8 structures have no junction row at all**, including LVUP 138+255 and LVUP 172+480.
- Serial numbers run 1–20 but only **19 rows** exist — serial 10 is absent from the sequence.

---

#### F-17 · `Fill Volume` column is corrupt
**Priority: Major · Confidence: High**
**Source:** `MCW VOL`, column 7

Sums to **3,99,78,64,034** — four orders of magnitude beyond any plausible project total — and
contains **158 consecutive identical values** of 9,53,813.25, with further runs of 119, 110 and 109.
A repeated constant over long runs is the signature of a formula filled against the wrong anchor.

---

#### F-18 · Cut and fill use inconsistent units in the same sheet
**Priority: Minor · Confidence: High**

| Column | Mean | Σ column | Reading |
|---|---:|---:|---|
| Cut Area (Sq.m.) | 22.3 | 1,25,215.7 | a genuine area |
| Cut Volume (Cu.m.) | — | 12,52,034.5 | = Cut Area × 10 m ✓ |
| Fill Area (Sq.m.) | **307.9** | **17,31,082.9** | not plausible as an area |

`Σ Cut Area × 10 m` matches the stated Total Cut. `Σ Fill Area` is used *directly* as Total Fill.
Pricing settles the reading: if Total Fill were understated tenfold the implied addition would be
**Rs 2,317 Cr** against a Rs 790 Cr civil cost — absurd. The column therefore holds per-10 m volumes
mislabelled "Sq.m.", and the stated total is correct.

*Recorded because it shows the method working: the rupee figure discriminated between two readings
and **downgraded** the finding rather than inflating it.*

---

#### F-19 · Utility shifting and escalation each appear twice with different values
**Priority: Minor · Confidence: Medium**
**Source:** `RECAP (HAM)`

| Row | Item | Value |
|---|---|---:|
| r22 | Cost of Utility shifting (excluding GST) | blank / 0.00 |
| r28 | Utility Shifting Excl GST | **Rs 42.37 Cr** |
| r24 | Escalation @ 5% for 4 years on (B) | 0.00 |
| r37 | Price Escalation @ 2.5% p.a. on (A) | **Rs 42.02 Cr** |

---

#### F-20 · Schedule A's summary contradicts Schedule A's own table
**Priority: Minor · Confidence: High**

Para 10 states **Pipe Culverts 69 · Canal Syphon 02**. The enumerated table in the same document
lists **71 Pipe Culverts, 21 Box Culverts and no row typed as Canal Syphon** — 92 rows, matching the
92 implied by para 10. The totals agree; the type classification does not. The DPR follows the
table convention ("Pipe Culvert = 71 Nos. including 02 Canal Syphon"), not Schedule A's summary.

---

#### F-21 · Arithmetic in contract schedules
**Priority: Minor · Confidence: High**

| Source | Check | Result |
|---|---|---|
| **Schedule D Annexure-II** (design speed deviation) | Σ of 14 section lengths | **24,756 m** vs stated **Total 24,760 m** |
| **Schedule C** tree plantation | Σ of 69 rows, trees | **4,050** vs stated **4,051** |
| **Schedule B §2.8.4** slip road, row 20 (144+700–145+100) | To − From = 400 m; RHS = 400 m | stated **Total 450 m** |
| **Schedule B §2.8.4** slip road, row 10 (148+250–149+560) | To − From = **1,310 m** | stated length **1,060 m** |
| **PATSC slide 18 / Schedule B §7.3.2**, viaduct Sr. 4 | 3 × 35.35 = **106.05 m** | stated **106.06 m** |
| DPR §13 EIRR | 2,168.47 − 806.79 = 1,361.68 | stated net benefit **1,361.69** |
| DPR §13 WPI | 167.50 / 122.00 = **1.3730** | stated ratio **1.375** |

In Schedule D the per-row arithmetic is correct on all 14 rows; only the total is out. In Schedule C
the length column sums exactly to 30,380 m; only the tree count is out by one.

---

#### F-22 · Printed formula and printed value disagree in the rigid pavement analysis
**Priority: Minor · Confidence: High**
**Source:** Pavement Design Table 7-3

| Row | Printed formula | Printed value | H × K | H × K × 2 |
|---|---|---:|---:|---:|
| BUC Tandem Axles | `H * K3 * 2` | 1,063,447 | **1,063,447** | 2,126,893 |
| BUC Tridem Axles | `H * K4 * 2` | 250,223 | **250,223** | 500,446 |

The doubling in the printed formula is not applied. The top-down rows print `J * K` with no factor
and match. Every input to Table 7-2 reconciles exactly (A, C, H and J all recompute to the stated
figures), so this is isolated to the two BUC rows.

**It does not change the design outcome** — every stress ratio in Tables 7-7 and 7-8 is below 0.45,
so allowable repetitions are infinite and cumulative fatigue damage is 0.000 either way. It is a
traceability defect, not a design failure, and should be reported as such.

---

#### F-23 · The same axle load spectrum is printed twice with different values
**Priority: Minor · Confidence: High**

| Table | Tridem 260–290 kN | Column sum | Stated |
|---|---:|---:|---:|
| Pavement Table 3-2 | 4.55 | **100.01** | 100.00 |
| Pavement Table 7-4 | 4.54 | 100.00 | 100.00 |

Rear single and rear tandem columns sum to exactly 100.00 in both.

---

### 2.3 Technical validation and standards

---

#### F-24 · The contract's Specifications and Standards schedule names the two-laning manual
**Priority: Critical · Confidence: High**
**Source:** Schedule D

| Location | Text |
|---|---|
| **Main body, para 2(a)** | *"Manual of Specifications and Standards for **Two Laning** with Paved Shoulder of Highways by the Indian Roads Congress — **IRC:SP:73-2018** referred to herein as **the manual**"* |
| **Annexure-I, para 1** | *"**Four laning** of the Project Highway shall conform to the 'Manual of Specifications and Standards for Four Laning of Highway' published as **IRC:SP:84-2019**"* |

This is a four-laning project. The operative clause of the schedule that defines which standards
govern names the **two-laning** manual and defines it as "the manual"; its own annexure names the
four-laning manual. Schedule B §2.1 and §2.3 then refer to "Section 2 of **the Manual**", and
Schedules B and C cite IRC:SP:84 throughout.

Geometric standards differ materially between IRC:SP:73 and IRC:SP:84 — carriageway and shoulder
widths, median, clearances, service road provisions. **Of everything in this audit, this is the item
most likely to matter and the least likely to be noticed**, because it sits in a clause that reads
as boilerplate.

---

#### F-25 · Design speed stated four ways
**Priority: Major · Confidence: High**

| Source | Design speed |
|---|---|
| **Schedule B §2.2** | *"All geometric features … designed for a design speed of **100 kmph** in Plain & Rolling Terrain except at locations where the design speed is restricted."* |
| **Schedule D Annexure-II** | **80 km/h** over 14 sections totalling **24,756 m — 44% of the project** |
| DPR Table 6-2 | **80–100 kmph** |
| DPR §6.3, §14 and Pavement §7 | *"design speed of **at least 80 kmph**"* |

Schedule D describes the restriction as applying "in few sections"; it covers 44% of the alignment.
Schedule B also quotes a single value for "Plain & Rolling" terrain, which IRC treats as two classes.

---

#### F-26 · A curve requiring improvement is absent from the design-speed deviation schedule
**Priority: Minor · Confidence: Medium**

Schedule B §2.3.1 lists 8 sharp curves, each *"Improvement with design speed of at least 80 kmph
shall be proposed"*. Seven fall inside a Schedule D Annexure-II 80 km/h section. The eighth —
**159+670 to 159+830** — does not; the nearest deviation sections are 152+103–153+203 and
161+500–162+330.

**Verify** whether that curve achieves 100 km/h, or whether Schedule D's list is incomplete.

---

#### F-27 · Vehicle Damage Factors cannot be read back to the axle load survey
**Priority: Major · Confidence: High**
**Source:** Pavement Design Table 3-1 against Table 5-1 (and Traffic Survey Table 8-1)

Surveyed VDF (Table 3-1): LCV **0.017** · Bus **6.528** · 2-Axle **2.009** · 3-Axle **2.997** · Multi-Axle **7.294**

The projection table prints **six** vehicle-type headings over a VDF row carrying **five** values:
`0.02 | 3.84 | 7.29 | 4.50 | 1.50`.

- **7.29** — the surveyed **Multi-Axle** VDF — is printed under the **"Truck / 3 Axle Truck"** heading.
- **4.50** and **1.50** appear nowhere in Table 3-1; no VDF was surveyed for truck-trailer or tractor.
- The lumped "BUS/2 Axle" value **3.84** against a count-weighted Bus+2-Axle+3-Axle VDF of **3.873**.

Recomputing 2026 MSA from the counts and the printed VDFs gives **1.835** against the stated 1.84,
so **the arithmetic reconciles and the MSA is not wrong** — the counts and factors were paired
correctly in the spreadsheet behind the table. **The printed table cannot be audited without
re-deriving that pairing**, which is the defect: VDF scales MSA directly, and MSA sets pavement
thickness.

---

#### F-28 · Pavement report describes a stretch outside this project
**Priority: Minor · Confidence: High**
**Source:** Pavement Design §6.1

> *"the thickness of the existing pavement crust … was measured along the project stretch from
> **Ch. 180+000 to Ch. 265+500**."*

Table 6-1 immediately below lists 18 trial pits from **124+000 to 174+900**, within this project
(116+670–172+900). The same consultancy covers NH-113 Padhi–Dahod; the quoted range reads as text
carried over from it. The report's own title page names both projects.

---

#### F-29 · Rigid pavement conclusion refers to an existing rigid pavement that does not exist
**Priority: Minor · Confidence: High**

Pavement Design p51: *"the adopted Pavement thickness for PQC layer is 300 mm **which is same as the
Existing Rigid Pavement**."*

DPR Table 2-2 records the existing pavement type as **Flexible**, and Table 5-1 lists all five
existing sections as Flexible.

---

#### F-30 · Unit labels in the joint design tables
**Priority: Minor · Confidence: High**

| Table | Quantity | Printed unit | Correct |
|---|---|---|---|
| 7-10 / 7-11 | Moment of Inertia of dowel bar, 51,471.85 | mm² | **mm⁴** |
| 7-12 | Cross-sectional area of tie bar, 113.097 | mm³ | **mm²** |
| 7-9 | Modulus of subgrade reaction, 55 and 300 | MPa | **MPa/m** |

Every value is numerically correct (πd⁴/64 for d=32 = 51,471.85; πd²/4 for d=12 = 113.097).
Table 7-6 labels the modulus correctly, so 7-9 is the outlier.

---

### 2.4 Document control

---

#### F-31 · The PATSC title slide names a different project
**Priority: Minor · Confidence: High**

Above the correct title, slide 1 carries:

> *"4-L+PS of Bijni to Mandi section from existing Km 202.815 to Km 208.000 of NH-20 (New NH-154)
> (Design Length 5.357 Km) including construction of Twin Tube Tunnel for a length of 3.500 Km"*

A different project on a different National Highway, in an issued appraisal presentation.

---

#### F-32 · Traffic forecast described as a regression on Assam
**Priority: Minor · Confidence: High**
**Source:** DPR §4.3

> *"the future traffic has been forecasted using transport demand elasticity approach by regression
> of vehicles of **Assam** with respect to socio-economic parameters viz. NSDP, PCI and Population
> growth."*

This is a Gujarat project. The Pavement Design report describes the same exercise correctly, as
*"linear regression models between the number of registered vehicles in the State of **Gujarat**"*.

Separately, DPR Table 4-5 and Pavement Table 4-1 both return **5.00% for every vehicle type in every
five-year band** — the elasticity exercise produces a flat floor value throughout. Pavement Table 4-1
labels its final band **"2056 to 2030"** (DPR Table 4-5 reads 2056 to 2060).

---

#### F-33 · An unfilled template placeholder in the contract
**Priority: Minor · Confidence: High**
**Source:** Schedule B, Annexure-I, para 1

> *"Geometric deficiencies, if any, in the existing horizontal and vertical profiles shall be
> corrected as per the prescribed standards for **[plain/rolling]** terrain to the extent land is
> available."*

The square brackets are in the issued document.

---

#### F-34 · The same code cited under two different titles
**Priority: Minor · Confidence: High**
**Source:** Schedule C

| Clause | Text |
|---|---|
| p4, item 10 | *"IRC SP 99 i.e., Manual of Specifications and Standards for **Expressways**"* |
| p16, cl 3.6.1 | *"IRC SP 99 i.e., Manual of Specifications and Standards for **Fours Lanning**"* |

---

#### F-35 · Bus facility counts
**Priority: Minor · Confidence: Medium**

| Source | Count |
|---|---|
| Schedule C cl 6.1 | **21** bus shelter locations enumerated |
| Schedule C cl 6.1 note | *"Bus Bays shall be provided at **07** locations"* |
| DPR Table 14-1 | **07 Bays / 20 Shelter** |
| Schedule C facility signs | **56** "Bus Stop" signs, *at Bus Bays* |
| Schedule C road marking | **28** "BUS STOP" word messages |

21 enumerated shelters against 20 in the DPR; 56 signs against 7 bays.

---

#### F-36 · Wildlife description contradicts the sanctuary description
**Priority: Minor · Confidence: High**
**Source:** DPR §7.8.3 against §7.8.6

§7.8.3 records that 2.76 km of the highway passes through Shoolpaneshwar Wildlife Sanctuary and
lists leopard, jungle cat, rusty spotted cat, sloth bear, four-horned antelope, giant squirrel and
flying squirrel among 267 vertebrate species.

§7.8.6 states: *"**No wild animals are recorded in the close vicinity of the project stretch except
monkeys, squirrels and birds.**"*

§7.8.15 then records that wildlife clearance *"will not be needed as realignment is proposed at WL
Sanctuary"*, while §7.8.3 describes the realignment as outside the **core zone** only.

---

## 3. Checks that passed

These matter as much as the findings — they are the evidence the checks are not generating noise.

| Check | Result |
|---|---|
| **Schedule B §2.10 vs issued TCS Schedule** | **126 of 126 intervals identical; zero TCS-number differences** |
| **PATSC cost slides vs `RECAP (HAM)`** | **all 17 sub-estimate line items and the total match exactly** |
| TCS Schedule PDF — Length vs (To − From) | 126/126 correct |
| TCS Schedule PDF — interval contiguity | 0 gaps, 0 overlaps across 56,230 m |
| Schedule B §2.10 — same three checks | all pass; Σ lengths = 56,230 m exactly |
| Cost Estimate TCS sheet — same three checks | all pass internally |
| Abstract sheets: quantity × rate = amount | 128 priced rows, 0 genuine mismatches |
| Schedule B bridge tables: Nos × Span = Total | 32 rows checked, only the 106.06 case out (F-21) |
| Schedule B service roads | Σ = 6,165 m, matches stated total and DPR Table 14-1 |
| Schedule B separators | Σ = 6,905 m, matches stated total |
| Schedule C signage subtotals | **all 10 category subtotals correct** (529, 487, 550, 454, 61, 5, 22, 108, 12, 12) |
| Schedule C tree plantation lengths | Σ = 30,380 m exactly |
| Schedule A culvert enumeration | 92 rows against 92 implied; ascending, no duplicates, all in range |
| Underpass vertical clearance vs Schedule B standard | 1×20 → 5.50 m (7 rows), 1×12 → 4.00 m (12 rows) — all compliant |
| `Minor Bridge` — existing + reverse chainage | constant 90,000 across 15/15 |
| `Minor Bridge` — design + reverse chainage | constant 86,758 across 15/15 |
| `Culvert` — duplicate design chainages | none among 117 entries |
| `MCW VOL` — chainage spacing | uniform 10 m across 5,621 intervals |
| DPR Table 2-1 lane configuration | sums to the stated 56.355 km |
| DPR §8.2 land acquisition table | every row and every column sums exactly |
| DPR §13 maintenance costs | 9 / 90 / 99 lakh per km × 56.35 km all reconcile |
| Pavement Table 7-2 | A, C, H and J all recompute to the stated figures |
| Pavement cumulative MSA | 72.72 at 2048; DPR Table 4-6 agrees; 75 MSA adopted is conservative |
| Pavement crust composition | 40+50+250+200 = 540 mm; matches DPR Table 6-6 |
| Axle load spectrum — single and tandem | both sum to exactly 100.00 in both tables |
| Civil cost identical across HAM and EPC recaps | Rs 790.08 Cr in both |

---

## 4. What the extractors got wrong

Recorded because the build spec's mitigations should rest on evidence, not caution. Three of my own
checks failed during this audit, in all three of the ways the real system must not.

**False positive — header misdetection.** The first quantity × rate pass reported 4 mismatches. All
four were **column-numbering rows** (`1 | 2 | 3 … 8`) read as data because the header detector
matched the row above. → *A table whose header count does not reconcile with its data rows is
quarantined, not guessed.*

**False positive — matching on magnitude alone.** A loosely written vertical-clearance check
reported 68 "violations" in Schedule B. All were culvert diameters and roadway dimensions caught by
a numeric range filter. → *A value means nothing until its column and its entity type are known.*

**False negative — a layout assumption caused a miss.** The bridge span check reported 0 mismatches
in 32 rows, but the parser assumed `Nos`, `x` and `Span` sit on separate lines. Where a sheet put
`3 x 35.35` on one line the row was skipped — and that is precisely the row where 3 × 35.35 = 106.05
is printed as 106.06. **The one row that mattered was the one the extractor could not see.**

That third one is the whole argument for the two-suite mutation harness. A logic-only test would
have scored this check at 100%. Only an end-to-end test against the source document exposes it, and
the gap between the two numbers is the extraction debt.

---

## 5. Committed check list

| ID | Check | Status |
|---|---|---|
| CHK-01 | TCS segmentation across three sources | **proven — F-01** |
| CHK-02 | Terrain classification consistency | **proven — F-02** |
| CHK-03 | Structure counts across documents | **proven — F-03, F-04** |
| CHK-04 | Structure counts across tables of one document | **proven — F-14** |
| CHK-05 | Project extent stated consistently | **proven — F-05** |
| CHK-06 | Cost figures: report vs workbook vs presentation | **proven — F-06** |
| CHK-07 | Survey location and coordinate consistency | **proven — F-07, F-08** |
| CHK-08 | Structure chainage and skew: contract vs DPR | **proven — F-09, F-10** |
| CHK-09 | Duplicate / conflicting totals in a sheet | **proven — F-11** |
| CHK-10 | Stated formula label vs computed total | **proven — F-12, F-22** |
| CHK-11 | One document's own figure stated twice | **proven — F-13** |
| CHK-12 | Derived quantities reconcile across sections | **proven — F-15** |
| CHK-13 | Cross-reference tables resolve to real entities | **proven — F-16** |
| CHK-14 | Cumulative column vs running sum; stuck-value runs | **proven — F-17** |
| CHK-15 | Unit and method consistency between parallel columns | **proven — F-18** |
| CHK-16 | Duplicate section identifiers | **proven — F-12, F-19** |
| CHK-17 | Summary vs enumeration within one document | **proven — F-20** |
| CHK-18 | Column totals vs row sums | **proven — F-21** |
| CHK-19 | Governing standard named consistently | **proven — F-24, F-34** |
| CHK-20 | Design speed stated consistently | **proven — F-25** |
| CHK-21 | Design inputs traceable to their survey | **proven — F-27** |
| CHK-22 | Text references a chainage inside the project | **proven — F-28, F-29** |
| CHK-23 | Unit labels on engineering quantities | **proven — F-30** |
| CHK-24 | Residual template text and placeholders | **proven — F-31, F-32, F-33** |
| CHK-25 | Interval contiguity, gaps, overlaps | **proven — passes** |
| CHK-26 | Length column vs (To − From) | **proven — passes** |
| CHK-27 | Quantity × rate = amount | **proven — passes** |
| CHK-28 | Chainage invariants (existing + reverse) | **proven — passes** |
| CHK-29 | Vertical clearance vs contract standard | **proven — passes** |
| CHK-30 | Signage and facility subtotals | **proven — passes** |
| CHK-31 | Earthwork by average end area (Tier A) | to build — `MCW VOL` has the inputs |
| CHK-32 | Pavement quantity from TCS widths × interval length | to build |
| CHK-33 | Pavement layer thickness vs design MSA (IRC:37) | to build |
| CHK-34 | Geometric parameters vs IRC at the governing design speed | needs the 625 MB zip |
| CHK-35 | TCS drawing widths vs TCS Schedule widths | to build — sheets are vector |

**30 of 35 checks are proven against this material** — 24 producing findings, 6 passing cleanly.

---

## 6. Revisions to the build plan

1. **Delete OCR from Phase 2.** Under 2% of pages are scanned.
2. **Build the xlsx reader before the PDF reader.** Most of the quantified findings come from the
   workbook, and it needs no extraction layer.
3. **Earthwork is Tier A, not Tier B.** `MCW VOL` gives cross-sectional areas at 10 m spacing.
4. **Rates are available** from the `RA` sheet, 172 rows of item code to rate. Exposure pricing needs
   no external source.
5. **Add a "stated formula vs computed value" check.** It found F-12 and F-22, it is cheap, and no
   competing entry will have it.
6. **Add a "residual template text" check** — a document that names another project, another state
   or another chainage range. Three findings, trivially detectable, instantly legible to any reviewer.
7. **Lead the demonstration with F-01.** Two contract documents agree to the interval; the cost
   estimate agrees with neither. Only a cross-document model finds it.
8. **Second demonstration: F-12.** A wrong formula on the top-line cost of the approval slide needs
   no domain knowledge to understand and is verifiable on screen in ten seconds.
9. **Third: F-24.** The contract names the two-laning manual for a four-laning project. This is what
   a domain expert on the panel will recognise as a real appraisal catch.
10. **Keep the passing checks and the extractor failures in the submission.** Both are evidence of
    discipline, and the false-negative case is the argument for the two-suite harness.

---

*Sample material supplied by NHAI for Hackathon 8.0 and used solely for that purpose. Not committed
to the repository.*
