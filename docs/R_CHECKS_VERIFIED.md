# R-checks: verified before building (02 Dec 2026)

Same rule as the T-checks: every figure here was read from the source documents (ingested page text in
`data/pramaan.db`, and the two workbooks opened directly) before the check was written.
Code: `app/validate/consistency.py` (R-02 … R-14), `app/validate/template.py` (TPL-02).
Tests: `tests/test_consistency.py`.

## Verdict per check

| Check | Audit's expected figure | What the documents say | Verdict |
|---|---|---|---|
| R-05 | 172+900 vs 172+898 | 172+900 on 187 pages (Schedules A–D title blocks, DPR page header); 172+898 on DPR p26 and p28 only (56.228 km). KMZ last marker 172+898. | **Confirmed.** Note: the DPR's own page header also says 172+900. |
| R-08 | "near Netrang" vs "Ch 121+150 near Sagbara" | DPR p17 §4.2: 121+150 near Sagbara. Pavement p12 and p15 (Table 3-1), Traffic p131 and p134 (Table 7-1): near Netrang. Traffic count station: Near Netrang Chokdi (CH. 172+300). 51.15 km apart. | **Confirmed.** |
| R-02 | "Plain and Rolling" vs 53/53 "Plain" | The count holds: 53/53 "Plain" in workbook 'TCS Schedule' G7:G59. The same sheet's summary says "Plain & Rolling" (G64:G71, B78), and the 53 rows are 136+100–170+823, 4-lane→6-lane (R-01's foreign segmentation). | **Number confirmed, meaning changed.** The finding says the column is not a terrain classification of this project. |
| R-03 | 26 / 26 / 30 / 15 | Schedule A lists existing bridges (21/20), not proposed ones. Proposed: 26 in DPR p26, DPR p57, Schedule B p44 (19 reconstructed p40 + 7 new p42), PATSC p15, workbook 'Bridge' (26 rows; RECAP 9B = Bridge!K31 = Rs 51,26,99,582 = DPR sub-estimate 9B). **30 is DPR Table 6-8** (4 new + 19 widening + 7 reconstruction). **15 is workbook 'Minor Bridge'/'Minor Bridge (2)'** at chainages km 17–73, outside the project; it feeds only Normative C54. | **Changed.** What is real: DPR Table 6-8 (30) vs 26 everywhere else. |
| R-04 | minor bridges 20 vs 21 | Schedule A §10 total: 20. Schedule A's own §8 table: 21 rows. DPR p11 and PATSC p39: 21. Major bridges (1), box culverts (21), pipe culverts (69 + 2 syphons = 71) agree. | **Confirmed, re-attributed:** Schedule A contradicts itself. |
| R-07 | TVC-2 stated 164+000, coordinate ~172+300 | KMZ projection: TVC-2's coordinates lie 19 m from the alignment at design 170+066 = existing ~172+260. The same DPR page's Table 4-2 prints those coordinates as 172+270. The table is in existing chainage (5 of 6 on-alignment rows within 35 m). Also TVC-1: 141+750 (Table 4-1) vs 137+800 (Table 4-2) for one coordinate pair, 1.2 km off the design alignment, so the KMZ cannot decide it. | **Confirmed** (in existing chainage). |
| R-09 | 136+310/136+305, 140+310/140+305, skew 20/– | Chainages confirmed (Schedule B p12 vs DPR Table 6-11 p33–34; the Plan & Profile draws 136+305 and 140+305). **The 20° skew is at LVUP 3 (128+035)**, not at the two LVUPs whose chainage differs; DPR prints "–". | **Confirmed, skew location corrected.** |
| R-10 | 147+960 vs 147+970 | Schedule B §7.1.3 footpath table p33: 147+960, 45°. §7.3.2 new-bridge table p41: 147+970, 45°. PATSC and Plan & Profile: 147+970. | **Confirmed.** |
| R-11 | 29 of 71 disagree (+ "22 #N/A") | 100 curves in REF1: 71 get a TCS, 29 get #N/A. Over each curve's extent: 40 agree, **28** carry a code the issued schedule does not give on the curve, 3 straddle an issued boundary and match only in part. **29 holds only by the midpoint rule.** "22" is not the #N/A count: it is how many of the 29 #N/A curves still carry an e%. REF1's own TCS table: 139 rows, 12 codes with no suffixes; 64 intervals identical to the issued 126. REF1's width table has no entry for 7A, 7B, 8A, 8B, 8C, 9A, 9B, 11A, 11B, 13A, 13B. | **Changed:** 28 definite + 3 partial; #N/A count is 29. |
| R-14 | 148+500 (§2.10) vs 148+250 (§5.4) | 148+250 in §2.8.4 slip-road table (p8), §5.3.1 rigid-pavement text (p25), §5.4 table (p26). 148+500 in §2.10 (p18), §6.1 table (p28) and the TCS Schedule. The p8 row starting at 148+250 prints a length of 1,060 m = 148+500–149+560. | **Confirmed, and wider than reported.** |
| TPL-02 | Abs-SR(Wid) titled Pipli – Bhavnagar | Confirmed (Abs-SR(Wid) and Mes-SR(Wid)). Also: Mes-Toll (Odisha Capital Region Ring Road; read by 47 formula cells in Abs-Toll), MES Sesa Retaining wall (Barpeta–Amingaon, Assam), Summ-Junction (Assam cross-roads; read by Normative's junction COUNTIFS). | **Confirmed, 4 groups.** |

## What did not hold, and is not claimed

- **R-14 and the drawing.** The Day-7 note said the drawn divided band "starts at about 148+300, which fits §5.4". The first departing station is 148+300 (stations every 20 m), but TCS-7A starts at 148+290. The band is the RHS flyover's profile, while the §5.4 rigid pavement is on the LHS. **So the drawing does not settle which start is right.** The finding does not cite it.
- **R-08 and the cause.** The DPR's 121+150 is its own OD-survey chainage near Sagbara (DPR Table 4-1, dated 21-04-2026). The axle-load sheets are dated 22–23 April, near Netrang. That suggests the DPR sentence carries the wrong location, but it is not proven, and the finding does not say so.
- **R-11's paved-width effect.** Widths for the issued suffixed codes are not in REF1, so the check does not compute how many curves get a different width. Not claimed.

## Side discoveries, not built
- Traffic Survey Report Table 7-1 (p134) prints LCV 6.528 and Bus 0.017. The Pavement report's Table 3-1 has LCV 0.017 and Bus 6.528, so the Traffic report has the two columns swapped.
- The Pavement report p8 calls the 137+800 count station "near Gangapur chowkdi". The Traffic report's TOC calls it "Near Sagbara (Ch. 137+800)", and its p21 says "Near Gangapur".
- The Pavement report dates the axle-load survey 22 April (p12), and the Traffic report says 23 April (p131).
- The workbook 'Bridge' sheet and Schedule B give the same 26 minor bridges with small chainage differences (for example 166+093 vs 166+053) and different spans (for example 127+505: 3×12 vs 1×36). The 7 new bridges are labelled "Reconstruction" in the workbook.
- The workbook's major bridge at 147+968 is 3×25, against 3×35.35 in Schedule B.
