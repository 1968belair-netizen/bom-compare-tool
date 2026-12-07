# Validation gate (plan 9.4)

No report goes to management or the SAP team until every box below is ticked.
jacob fills this in on the work laptop. Write results here only as counts and
yes/no; real part numbers and file contents stay in `local/` and `output/`.

All commands run in **Command Prompt** in the repository folder, after:

1. `.venv\Scripts\activate`
2. `set PYTHONPATH=src`

Each validation command writes a workbook to `output\` (Summary sheet plus a
detail sheet), prints every check, and ends with `RESULT: PASS` or
`RESULT: FAIL`.

---

## Gate status

| Step | What | Done | Date | Notes |
|---|---|---|---|---|
| 1a | Macola load accuracy, 3–5 models | ☐ | | |
| 1b | SAP load accuracy, same models | ☐ | | |
| 2 | Hand check of 4HTE-15-2NU-0K | ☐ | | |
| 3 | Known-case tests green | ☐ | | |
| 4 | No silent drops on every real run | ☐ | | |
| 5 | Gate passed: OK to share with management | ☐ | | jacob signs off |

---

## Step 1a. Macola load accuracy (SQL vs printed report)

The SQL explosion must match the Macola printed indented BOM report line for
line, extended quantity against extended quantity (9.6.5). Printed reports can
be older than live Macola (9.6.6), so a difference is **explained**, not counted
as an error, when it is only a description change or a line whose start/end
date falls between the printed date and the as-of date.

For each of 3–5 models:

1. Export the printed report to Excel and save it as `local\printed_<MODEL>.xlsx`.
   Note the date the report was printed.
2. Run the check. Best: load Macola **as of the printed date**, so date-driven
   differences mostly disappear:
   `python -m bom_compare.validate macola-load --live-model <MODEL> --as-of <PRINTED DATE> --printed local\printed_<MODEL>.xlsx --printed-date <PRINTED DATE>`
   Until the live loader is merged, use a saved query result instead of `--live-model`:
   `python -m bom_compare.validate macola-load --macola local\<MODEL>_query.csv --printed local\printed_<MODEL>.xlsx --printed-date <PRINTED DATE>`
3. Read the result:
   - **Match**: same line, level, extended qty and unit.
   - **Explained: description changed**: same line, the description differs (for example a newer "REPLACED BY").
   - **Explained: date-driven**: the line starts after the printed date, or ended between the printed date and the as-of date.
   - **Check: likely date-driven**: the printed line is inactive in live Macola but there are no dates to prove when it changed. Look it up and write the reason in the notes.
   - **Load error**: qty, unit or level differs, or a line is on one side only with no explanation. The gate cannot pass with any load error.
4. Pass for a model = 0 load errors and every "Check" line explained in the notes.

| Model | Printed date | SQL lines | Printed lines | Match | Explained | Checked | Load errors | Pass |
|---|---|---|---|---|---|---|---|---|
| 4HTE-15-2NU-0K | | | | | | | | ☐ |
| | | | | | | | | ☐ |
| | | | | | | | | ☐ |

The printed report is read **by position**, not by header text (its header row
is shifted against the data): A level, B item, C description 1, D extended qty,
E unit, L item again. Header, model, "Item Revision" and footer rows are skipped
automatically. The layout is in `tests/fixtures/macola_printed_report_headers.txt`.
Items are matched without dashes and without leading zeros, because Excel drops
them from numeric item numbers. If columns B and L ever disagree, the check fails.

## Step 1b. SAP load accuracy (loader vs RawData)

The SAP loader must reproduce RawData exactly: row count, material, quantity,
unit, phantom flag, and phantom paths. Phantom paths are checked against the
RawData rule confirmed on the real export (a phantom and its components share
Order level and Order path, components follow the phantom, direct components
have both blank), written separately from the loader.

1. `python -m bom_compare.validate sap-load --sap local\<export>.xlsx`
2. Pass = every check OK. The order quantity comes from the RawHeader sheet; add
   `--order-qty N` only if RawHeader is missing.

| Model | RawData rows | Loaded | Phantoms | Rows under a phantom | Differences | Pass |
|---|---|---|---|---|---|---|
| 4HTE-15-2NU-0K | 238 | | | | | ☐ |
| | | | | | | ☐ |
| | | | | | | ☐ |

## Step 2. Hand check of one full model

1. Run the comparison for 4HTE-15-2NU-0K (see README).
2. Go through the Side by side and Anomalies sheets. For every finding, write
   in a copy of the report kept in `local\`: **Confirmed** or **Explained** plus why.
3. Pass = every finding confirmed or explained, and nothing found by hand that
   the tool missed.

Findings: ___ confirmed, ___ explained, ___ missed by the tool (must be 0).

## Step 2b. Validation against Diego's manual comparisons (jacob, 2026-12-07)

Validation uses Diego's manual SAP | Macola comparisons, not new hand checks. It measures **findings**, per
model (jacob, 2026-12-07):

1. **Diego's flags** (orange = SAP only, yellow = note, red = packaging, and any text in his notes column):
   *caught* (a tool correction names a part of the flagged block), *mislabelled* (caught, but by a correction of
   the wrong kind), *missed*. A flag on parts both sides list the same way is "no BOM difference" (a note, not a
   difference the tool could catch).
2. **Contradictions**: a tool correction on a part Diego shows as a matched pair on the same row, unless the
   difference is a quantity (Diego's sheet has no quantities).
3. **Tool-only findings** Diego's method can't show (quantity differences, the reman groups): listed as "needs
   a person to confirm", not as disagreements.

The old part-number count (agree / tool only / Diego only) mostly reflects how each side lists groups; it stays
as an appendix. Script (writes the Markdown below, part numbers and Keys only):

    python -m bom_compare.diego_check <model>_CORRECTIONS_<date>.xlsx local\<Diego's model>.xlsx --title "..." --md out.md

Every result is a snapshot of its SAP export date: Diego's file may come from newer SAP data, so a difference
can be a fix he already made. The files stay in `local\`.

| Model | Family | SAP material | Tool's SAP export | Measured by | Flags caught | Contradictions |
|---|---|---|---|---|---|---|
| 4PE-12-2NU-0D | CE4 | 100035061 | CS12 2026-12-07 (identical to 2026-12-04) | script, 0.9.8 branch | 8 of 8 | 0 |
| 4PE-15-2NU-1Y | CE4 | 100035067 | CS12 2026-12-07 | jacob by hand, v0.9.7 (result 2) | all | 1 (row 15) |
| 6FE-44-2NU-0D | BE6 | 100035155 | export of 2026-12-07 | jacob by hand, v0.9.7 (result 3) | all, SE-B5 mislabelled | 3 (rows 13–14, 26) |

4PE-15 and 6FE-44 are rerun with the script after 0.9.8 is released (their exports are on jacob's side); the
numbers go into `docs/management_summary.md` as "Diego's flags caught: x of y; contradictions remaining: z".

#### 4PE-12-2NU-0D vs 100035061 (CS12 2026-12-07)

- Tool: SAP export of **2026-12-07**. Diego's sheet saved **2026-12-07 13:30** (its SAP data may be newer: a difference can be a fix already made).
- **Diego's flags caught: 8 of 8** (0 mislabelled, 0 missed); 5 more flag(s) are notes on parts both sides have (no BOM difference to catch). **Contradictions: 0.** Tool-only findings for a person to confirm: 7.

1. Diego's flags

| Row | Flag | Part numbers | Result | Tool correction(s) |
|---|---|---|---|---|
| 49 | note (yellow) | 30227384 | no BOM difference (note on matched parts) | - |
| 53 | note (yellow) | 30227385 | no BOM difference (note on matched parts) | - |
| 68 | note (yellow) | 34703503, 34703503 | caught | #5 DUP:34703503 |
| 69 | note (yellow) | 34703501 | caught | #5 DUP:34703503 |
| 71 | SAP only (orange) | 30809416 | caught | #5 DUP:34703503 |
| 72 | note (yellow) | 34703503 | caught | #5 DUP:34703503 |
| 98 | SAP only (orange) | 30800396 | no BOM difference (note on matched parts) | - |
| 145 | SAP only (orange) | 30809346 | caught | #3 PAINT |
| 146 | SAP only (orange) | 30809347 | caught | #3 PAINT |
| 147 | SAP only (orange) | 30809348 | caught | #3 PAINT |
| 162 | note text | 30227384, 30227384 | no BOM difference (note on matched parts) | - |
| 167 | note text | 30227385, 30227385 | no BOM difference (note on matched parts) | - |
| 173 | packaging (red) | 99000600, 39451701, 39401701, 963700002, 903210607, 900410616 … | caught | #2 PACKAGING |

2. Contradictions (tool correction on a part Diego shows as a matched pair, not a quantity)

None.

3. Tool-only findings Diego's method can't show (needs a person to confirm, not a disagreement)

- #1 NO-RULE:CHANGE:500000037826
- #4 GROUP-QTY:30802222:30800057
- #6 RENUM:996000101:500070639
- #7 REPL:37270411:37270401
- #8 EMPTY:30800183
- #9 QTY:36610121
- #10 QTY:37810315

<details><summary>Appendix: part-number count (how each side lists groups)</summary>

##### Part numbers

- Tool: SAP export of **2026-12-07** (123 part numbers on 'Evidence'). Diego's sheet: saved **2026-12-07 13:30** (48 part numbers he marks or counts differently); the SAP data behind it may be newer than the tool's, so a Diego-only or tool-only part can be a fix already made in SAP.
- Agree: 26. Tool only: 97. Diego only: 22.

| Result | Part numbers |
|---|---|
| Agree | 30213102 (#1, count differs), 30227786 (#1, count differs), 30227787 (#1, count differs), 30809346 (#3, SAP only (orange)/count differs), 30809347 (#3, SAP only (orange)/count differs), 30809348 (#3, SAP only (orange)/count differs), 34703501 (#5, count differs/note (yellow)), 34703503 (#5, count differs/note (yellow)), 36610321 (#8, count differs), 37270405 (#1, count differs), 37270411 (#1, count differs), 37590901 (#1, count differs), 39401701 (#2, packaging (red)), 39451701 (#2, packaging (red)), 39520412 (#2, count differs), 500006996 (#3, count differs), 500070639 (#6, count differs), 900410616 (#2, packaging (red)), 900410620 (#2, packaging (red)), 901010600 (#2, packaging (red)), 903210607 (#2, packaging (red)), 963700002 (#2, packaging (red)), 995000103 (#2, count differs), 995000109 (#2, count differs), 996000101 (#6, count differs), 996001402 (#2, packaging (red)) |
| Tool only, correction #1 (Judgment): NO-RULE:CHANGE:500000037826 | 300004809, 300004816, 300080075, 300080078, 300080081, 300080082, 300080091, 300080097, 300080098, 300080100, 300080108, 300080109, 300080119, 300080149, 300080150, 300080151, 300080158, 300081304, 300084253, 30111501, 30111502, 30227782, 30227783, 30227784, 30227785, 30227788, 30227789, 30292606, 30292607, 30292608, 30295204, 30295205, 30406148, 30406159, 30406160, 30406161, 30406162, 31100402, 31100403, 31103702, 31200408, 31421602, 32500040, 36150121, 36200108, 36200115, 37230102, 37251513, 37251514, 37251515, 37251516, 37271202, 37294902, 37503105, 37503106, 37503107, 37503803, 38000752, 38005614, 38005621, 38015606, 38019821, 38030604, 38030631, 38030632, 38191102, 38220104, 38310304, 500070074, 500070359 |
| Tool only, correction #2 (Judgment): PACKAGING | 500006991, 500006992, 500006993, 500070345, 500070631, 500070646, 963700003, 995000102, 996002301 |
| Tool only, correction #3 (Judgment): PAINT | 91025455 |
| Tool only, correction #4 (Exact): GROUP-QTY:30802222:30800057 | 36180203, 37200339, 38010405 |
| Tool only, correction #7 (Judgment): REPL:37270411:37270401 | 37270401 |
| Tool only, correction #8 (Exact): EMPTY:30800183 | 30800183 |
| Tool only, correction #9 (Exact): QTY:36610121 | 36610121 |
| Tool only, correction #10 (Exact): QTY:37810315 | 37810315 |
| Tool only, correction #11 (Judgment): LEFTOVER:37806602 | 37806602 |
| Tool only, correction #12 (Judgment): LEFTOVER:99000000 | 99000000 |
| Tool only, correction #13 (Judgment): MFG-KIT:30111501 | 30111501X, 50111500 |
| Tool only, correction #14 (Judgment): MFG-KIT:30237125 | 30237125, 30237125X, 50237150 |
| Tool only, correction #15 (Judgment): MFG-KIT:30523501 | 30523501, 30523501X, 50523500 |
| Diego only | 30227384 (count differs/note (yellow)), 30227385 (count differs/note (yellow)), 30800396 (SAP only (orange)/count differs), 30809416 (SAP only (orange)/count differs), 31101209 (count differs), 34343006 (count differs), 34595003 (count differs), 36612401 (count differs), 36612402 (count differs), 37242201 (count differs), 37242203 (count differs), 37590404 (count differs), 38110156 (count differs), 38110801 (count differs), 38130104 (count differs), 38130106 (count differs), 38200203 (count differs), 38200204 (count differs), 38220155 (count differs), 80411209 (count differs), 910011502K (count differs), 99002102 (count differs) |

</details>

Reading of the 4PE-12 result:
- Every Diego flag with a BOM difference is caught, and the SE-B5 rows (68–72) are now the duplicate row
  (item c) instead of a kit row. The five "no BOM difference" flags are notes on the piston groups
  30227384/30227385 and on 30800396, which both sides list the same way.
- Tool-only #1 is the 17 reman/variant groups without selection rules (change 500000037826). Diego's sheet
  leaves the reman housings out; jacob asked Diego why (open question). Correction #1 stays High.

#### 4PE-15-2NU-1Y vs 100035067 (result 2, jacob, v0.9.7)
All Diego flags caught. Diego agrees on: SE-B5 duplicate 34703503 (mislabelled as a kit row in v0.9.7, fixed by
c), paint hardeners/primer, 30295205 vs 302952-03, packaging, gasket kit 372831-08 moved into 37282206. Diego
doesn't list the reman groups (tool-only, to confirm). Contradiction: row 15 (30237126), plus raw castings and
machining labour shown as differences. Fixes built in v0.9.8:
- g. Liquids L ↔ GAL/GA (1 gal = 3.785 L): oil 500072808 2.6 L = 793-5101-55 0.69 GA is the same amount. KG is
  still never converted.
- h. Macola manufacturing steps (raw casting: RAW / RAW CSTG or number 5xxxxx-00; machining labour: number ending
  -X or MACH LBR) go to "No action needed (Macola leftovers)"; a kit row whose only Macola contents are such lines
  is closed. Kits 30111502, 30523601, 30237125, 30237126, 502371-50; 30111501, 30523501 on 4PE-12.
- i. Row 15: Macola has 302371-26 under 302361-79 > 302752-44. Nested parts are matched at any depth before
  saying Macola dropped a part ("In Macola deeper in the BOM").
- j. 378066-01 'OBSOLETE LBL…' is a Macola leftover like 378066-02.
- k. "Family findings" sheet: a finding on two or more models of one family is listed once, "Probable fix on the
  <family> master BOM", with the models.

#### 6FE-44-2NU-0D vs 100035155 (result 3, jacob, v0.9.7, family BE6)
All Diego flags caught; the SE-B5 duplicate was mislabelled (fixed by c and l). Contradictions: rows 13–14
(34703503) and 26 (37241503), plus raw castings / machining labour. Fixes built in v0.9.8:
- l. Nested matching: 34703503 under Macola kit 34350213 is matched; in SAP it is under 30809416 and inside
  34350248.
- m. One row per SAP-only group: "group without selection rule or not used in US; add a rule or remove it"
  (300004929, 5 parts; 300004936, 2 parts).
- n. Replacement pairs also come from Macola "USE UP STCK, RPLCD BY <new>" and "OBS REPLACED BY": Macola 37241501
  → SAP 37241503 is a match.
- o. Packaging includes everything under a Macola 099-xxxx-xx group and the matching SAP groups (300004887,
  300083681); the 500070631 / 500070646 rows move into packaging.
- p. 500006994 "INSTR QR,KB-120-8,SEMIHERM,CO2" on a non-CO2 model: High, "CO2 instruction on a non-CO2
  compressor".
- q. Cross-family rows in Family findings: "Probable global fix". Seen on all three models: reman groups, SE-B5
  duplicate, paint 2-part with the empty primer phantom 30809347, CO2 instruction 500006994, 099-0000-00 /
  OBSOLETE labels (no action).

## Step 3. Known-case tests

The cases jacob found by hand are rebuilt with fake numbers in
`tests/fixtures/known_cases.py`, each with the finding the tool must report:

| Case | Expected finding | Waiting on |
|---|---|---|
| 13 housing phantoms | "Same group type repeated", 13 phantoms | |
| Empty expected phantom | "Phantom with no components" | |
| Only the empty phantom flagged | phantom with components not flagged | |
| SAP phantom linking | components under their phantom | |
| Empty phantom on a physical part | high-severity anomaly, separate from housings | |
| Piston subassembly vs part | "Group in one system, single part in the other" | |
| Cylinder head GRP vs single line | same | |
| M8×16 screw number difference | Missing in SAP + Missing in Macola | |
| M8×16 suggestion | suggested pair, never auto-accepted | |
| Same contents, different group number | Group map status | |
| Oil 0.7 GA vs 2.6 L | Converted match | |
| Dash strip (708072-35 = 70807235) | Match | |
| Both original numbers shown | Layer 1 shows both as given | |
| Overlapping effective dates | anomaly | |
| SAP part obsolete in Macola | finding | |
| Obsolete line not compared | kept, not in Layer 1 | |
| GRP vs phantom rule disagree | anomaly | |

1. `python -m pytest -q`
2. Pass = no failures **and no xfailed tests** in `tests/test_known_cases.py`
   (`python -m pytest -q tests/test_known_cases.py -rx` lists any still waiting).

## Step 4. No silent drops

Every input line must appear exactly once. Two separate checks:

- `report.py` checks it on every run and stops the run if a line is missing.
- `validate report` reads the written workbook back, independently: every
  input line once on *All lines* with its number as given, every active part
  line compared exactly once, every inactive line marked inactive and not
  compared (and on *Inactive in Macola* once, when that sheet exists), and each
  Layer 1 quantity equal to the sum of its lines.

For each real report:
`python -m bom_compare.validate report --report output\<MODEL>.xlsx --macola local\<MODEL>_query.csv --sap local\<export>.xlsx`

Pass = `RESULT: PASS` for every report used in steps 1–2.

## Step 5. Sign-off

When steps 1–4 pass, tick step 5 with the date. Only then share the
13-housing finding and the first report with management and the SAP team.

---

## Golden report (for developers)

`tests/validation/golden_synthetic_report.json` holds every cell of the report
built from the synthetic fixtures (run time and version masked).
`tests/test_validation.py::test_golden_report` fails on any cell change and names
the cells. When a report change is intended:

1. `python tests/validation/regenerate_golden.py`
2. Review the JSON diff in the pull request (one line per sheet row).
