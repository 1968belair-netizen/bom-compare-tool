# Decisions

Approved by jacob on 2026-12-03: every recommended option below, plus the additions marked as such.
Moved here from `docs/questions.md`, which now holds only open questions.
Each entry keeps the question, the options and the option that was chosen ("Recommended" = the decision).

## A. Discovery integration

**A1. Leading zeros on Macola numbers.** Plan 9.6.1 says strip dashes (Macola) and leading zeros (SAP). SAP never shows leading zeros on all-digit materials, so a Macola `0990-02` can only ever appear in SAP as `99002`.
Options: (a) strip leading zeros on both sides when the number is all digits after dash removal; (b) strip them on SAP only.
**Recommended: (a).** Numbers with letters (`099002102X`) keep their zeros either way. Went with (a) (`normalize.match_key`). Originals are always shown.

**A1 addition (jacob, 2026-12-03): "Match key collision".** If two different original numbers in one system give the same match key, they are not merged: each is matched on its own original number, and the anomaly "Match key collision" lists them. Built in PR #13.

**A2. Which Macola signal makes a line a group (`is_phantom`).** Options: (a) either signal (rule M + N + components, or "GRP" in the description); (b) the rule only; (c) both.
**Recommended: (a)**, because disagreement is flagged anyway ("Phantom signals disagree" anomaly), so nothing is decided silently. Went with (a). `phantom_signals` holds `both`, `rule only (disagree)`, `GRP only (disagree)` or blank.

**A3. Macola unit column.** The query returns the BOM line unit (`line_uom` = `mfg_uom`) and the item master unit (`item_uom`).
**Recommended: line unit, item unit only when the line unit is blank**; a warning counts lines where they differ. Went with that.
**Answered 2026-12-03 (laptop):** the printed report shows the BOM line unit (`mfg_uom`), 137 of 137 lines; line and item units are identical on all 230 lines of 4HTE-15-2NU-0K. Decision: compare on `mfg_uom`, keep the item unit as the `item_unit` column, and flag each line where they differ ("Line unit differs from item unit" anomaly).

**A4. Query columns vs the tool's own checks.** The query returns `qty_extended`, `active_path` and `active_same_component`. The tool recomputes all three itself (independent check) and warns when they differ.
**Recommended: the tool's own values win**, with a warning. Went with that.

**A5. Duplicate lines.** Only ACTIVE duplicates are flagged ("Same component active twice (overlapping dates)" when Macola has start dates, "Duplicate line in one group" otherwise). An old line plus its active replacement is not a duplicate.
**Recommended: as built.**

**A6. Active group whose components are all inactive.** It has nothing under it on the as-of date, so Layer 1 compares it as a part (like an empty phantom).
**Recommended: as built**; it also shows on the inactive list through its children.

**A7. "Obsolete / inactive line" anomaly** lists only lines inactive for their own reason (obsolete flag, not yet effective, ended), not every line under an inactive parent, to keep the sheet short. All of them stay in the line table with a reason.
**Recommended: as built.**

**A8. Packaging the SQL files (for D).** `macola_sql` looks for `sql/` in: `sql_dir` from config.local.ini, the PyInstaller bundle (`_MEIPASS/sql`), next to the .exe, the repo, the current folder.
**Recommended: D bundles `sql/` as data in the one-folder build.**

## B. Layer 2

**B1. Do migration-mapping claims that agree with the BOMs count as matches?**
Options: (a) no, they become "Proposed – confirm" rows that a person confirms in the Cross-reference sheet; (b) yes, apply them automatically when quantity, unit and group agree.
**Recommended: (a)**, because the plan says nothing from the migration is trusted by default. Went with (a).

**B2. Group map statuses beyond the six in the plan.**
Groups with no counterpart need a status so every group appears exactly once. Options: (a) add "Only in Macola" and "Only in SAP" (Review); (b) fold them into "Content differs".
**Recommended: (a)**. Went with (a).

**B3. How to tell an empty phantom on a physical part (High) from an empty housing phantom (Review).**
Options: (a) description keywords, editable lists in `groups.py` (housing words win, then physical words such as NAMEPLATE, VALVE, LABEL, PAINT, OIL, SCREW, GASKET, then assembly words such as GRP, COMPL, ASSY), with anything else "Empty phantom, not classified" (Review); (b) a user-edited classification sheet; (c) treat every empty phantom as High.
**Recommended: (a) now, (b) later if the lists miss real cases.** Went with (a). Laptop answer (2026-12-03): 30809163 "Eccentric shaft" is a phantom wrapping one physical part (shaft 30111860, same description), empty in this order, so the model's shaft is missing: **High**. Added rule, checked before the keywords: an empty phantom whose description equals a physical (non-phantom) part's elsewhere in the same BOM is "Empty phantom on a physical part" (High) and names that part. The same rule will catch 30809143 (housing) and 30809169 (piston/rod) if their physical twins are on the order.

**B3 addition (jacob, 2026-12-03).** For an empty phantom on a physical part (e.g. the eccentric shaft), also report where the physical twin sits on the order: parent phantom, path, input row and SAP Order path, so validation can see whether 30111860 belongs to this model or to another model's housing. Built in PRs #12 and #13.

**B4. When are two groups with different numbers "similar" (Content differs) instead of unrelated?**
Options: (a) at least half of the larger group's part numbers are shared; (b) a stricter 75 %.
**Recommended: (a)**, it catches the housing case from section 2.3 (all but the screw shared). Went with (a); the cut-off is `SIMILAR_MIN` in `groups.py`.

**B6. Which unit changes across a phantom are High?**
Options: (a) only when the phantom's own unit is not a count unit (EA/PC) and differs from the component's, e.g. top coat phantom 0.328 KG with paint 1 GAL; (b) every phantom/component unit difference, which would also flag every 1 PC phantom holding oil in L or paint in KG.
**Recommended: (a)**, because a phantom counted in pieces multiplies through correctly. Went with (a). Layer 1 showing those flattened quantities as "Unit mismatch – review" needs `compare.py` (Package A/C); `groups.unit_change_lines()` gives the affected lines.

**B5. Which part matches count when matching groups by contents?**
Only exact numbers and confirmed cross-references. Suggestions and mapping proposals count from the next run, after a person confirms them. No alternative proposed; listed so it is a visible decision.

## C. Excel report and pipeline

**C1. How does a report stop saying "NOT VALIDATED"?**
Options: (a) `--validated-by "<name> <date>"` on the command line / `RunOptions.validated_by`, printed on the Summary; (b) a setting in `config.local.ini`, so every run on the laptop is marked validated; (c) never automatic: you remove the banner by hand.
**Recommended: (a)**, because it is a deliberate act per run and records who signed off. Went with (a).

**C2. SAP numbers on the sheets: as given (`000000000070000101`) or without leading zeros?**
Plan 9.6.1 says every sheet shows the original number from each system. Options: (a) original as given; (b) zeros stripped for readability, original kept on 'All lines'.
**Recommended: (a)**, per 9.6.1. 'Parts compared' uses the matching key (no zeros, no dashes). Went with (a).

**C3. Inactive Macola lines on 'Side by side'?**
Options: (a) left off 'Side by side', listed on 'Inactive in Macola' and 'All lines'; (b) shown greyed out on 'Side by side'.
**Recommended: (a)**, keeps the management view to what is compared (9.6.3). Went with (a).

**C4. Per-model sheet name.** The plan says "per-model sheet". The sheet is named 'Side by side' (one model per run), with the model in the title and page header, so it can be found and read back the same way every time. Recommended and went with this.

**C6. Empty phantoms listed twice?** The scaffold lists every empty phantom as "Phantom with no components"; Layer 2 classifies them (physical part = High, housing/assembly = Review). Options: (a) show only the Layer 2 classification when Layer 2 runs; (b) show both. **Recommended: (a)**, one row per finding. Went with (a).

**C7. Unit change across a phantom.** Applied in the report step (`report.apply_unit_changes`) using Layer 2's `groups.unit_change_lines`, so `compare.py` is unchanged: the part's Layer 1 row becomes "Unit mismatch – review" (High), both original quantities stay, the converted quantity and difference are blank, and the note says which phantom line caused it. Recommended and went with this.

**C5. Sample report in the repo.** `docs/samples/sample_report_synthetic.xlsx` (fake data only) is force-added although `*.xlsx` is gitignored. Recommended: keep it as the one allowed workbook, so you can open the layout without running anything.

## D. Windows form and packaging

**D1. Where does the packaged app look for `config.local.ini`?**
Options: (a) next to `BOMCompare.exe`; (b) `%APPDATA%\BOMCompare\`; (c) the repository folder.
**Recommended: (a)**, one folder holds everything and an update only means keeping that one file.
Went with (a) in `docs/INSTALL.md`. Package A (PR #7) already reads it there; when frozen
(`sys.frozen`) it should look in `Path(sys.executable).parent` first. Wired in when C/A merge.

**D2. Window only, or a console window too?**
Options: (a) windowed exe, errors shown in the form; (b) console exe that also shows a black window.
**Recommended: (a)**. Went with (a). `--self-test` writes `self_test.log` because there is no console.

**D3. What does `--self-test` run on?**
Options: (a) bundle the synthetic fixture module `tests/fixtures/synthetic_boms.py` (fake data only) into the app;
(b) keep a separate copy of fake data inside `src/bom_compare/ui/`.
**Recommended: (a)**, it stays in step when Package A changes the fixture to the real column names.
Went with (a).

**D4. How does jacob get the app?**
Options: (a) zip artifact on each Actions run (kept 30 days); (b) a GitHub Release per version.
**Recommended: (a) now, (b) once the validation gate (9.4) passes.** Went with (a).

**D5. Default output folder.**
Options: (a) `Documents\BOM Comparison Output`; (b) an `output` folder next to the exe.
**Recommended: (a)**, the app folder gets replaced on update. Went with (a); the form lets you change it.

## E. Validation harness

**E1. Printed-report export headers.** ~~Guess header aliases.~~ **Answered by the laptop (2026-12-03):** the header row is shifted against the data, so the tool reads columns by position (A level, B item, C description 1, D extended qty, E unit, L item again) and skips non-data rows. Layout committed as `tests/fixtures/macola_printed_report_headers.txt`. Closed.

**E2. Does the printed report list inactive lines?** Discovery says it carries a line-activity marker. Options: (a) compare printed lines to active SQL lines only and use inactive SQL lines to explain printed lines the live data no longer has; (b) compare against all SQL lines. **Recommended: (a)**, since the explosion matched the printed report with `active_path = 1`. Went with (a).

**E3. Lines with no dates to prove a date-driven change.** Options: (a) class them "Check: likely date-driven" and fail the gate until jacob writes the reason; (b) count them as explained. **Recommended: (a)**: the tool shouldn't explain away what it can't prove. Went with (a).

**E4. Golden file format.** Options: (a) JSON with one line per sheet row, readable in PR diffs; (b) a committed .xlsx (binary, unreadable diffs, and `*.xlsx` is gitignored). **Recommended: (a)**. Went with (a). Any PR that changes the report on purpose (A, B, C) regenerates it with `python tests/validation/regenerate_golden.py`.

**E5. Waiting known cases.** Cases for features not merged yet are `xfail(strict=True)`, so they turn into failures the moment the feature works and the marker must be removed. Options: (a) strict (forces cleanup, may surprise the merging thread); (b) non-strict (silent). **Recommended: (a)**. The thread whose merge flips a case drops its marker in the same PR, or E does right after. Went with (a).

**E6. Pipeline hook.** `validation.check_workbook_lines(path, macola, sap)` re-reads the written workbook. Options: (a) C's `pipeline.run` calls it after writing and stops on failure; (b) only the `validate report` command runs it. **Recommended: (a)**, so every real run gets both checks. Left to C; available now.

## jacob, 2026-12-03 (afternoon)

**Printed report date for 4HTE-15-2NU-0K: 2026-12-02** (the export file was last saved that day; jacob is confirming with his boss). Validation against that printed report uses 2026-12-02 as the printed date.

**Printed report column J ("second item number") is not Macola data.** It is jacob's boss's own CONCATENATE formula. Ignore it (this replaces the "display truncation" reading in plan 9.6.7).

**Other-model phantoms on the SAP order (order issue).** An SAP phantom whose description names a model (family + size, e.g. `4JTEU-15L`, `4HTEU-20L`), none of which is the model being compared, is an "Other-model phantom (order issue)". ~~A trailing `U` on the family is ignored (`4HTEU-15` = `4HTE-15`)~~ (replaced later the same day: model names match only exactly, see "Model names" below); a phantom whose description names no model is never flagged. The phantom and every line under it:
- are tagged "Other-model phantom (order issue): <model>" on 'All lines' and shown on 'Side by side' (grey), never paired with Macola lines;
- are not compared in Layer 1 or Layer 2 and are left out of 'Discrepancies', with a note at the bottom of that sheet counting how many lines were moved and why;
- appear as ONE High finding per phantom on 'Anomalies' and in the Summary's "Order issues" list (model and line count).
The Summary's Headline shows "Real differences (high-severity parts)" and "Other-model phantom lines (order issue)" as separate counts. The no-drop checks (report and `validation.check_workbook_lines`) accept these lines as not compared only when whole phantom groups are tagged on 'All lines'. Built in `order_issues.py`.

## jacob, 2026-12-03 (Excel report style)

Readability first. The Windows form follows the RMA Tools style fully; the Excel export follows it lightly.
- **Layout of every sheet:** row 1 is a title band with the sheet title in CAPITALS (the only place capitals are used) and the BITZER logo on the right; row 2 is a one-line description of what the sheet shows; the table header follows on row 3 (row 4 on 'Side by side', under its Macola / SAP / Result band). Panes are frozen under the header, the filter sits on the header row, and printing repeats the header on every page.
- **Plain, full column headers** that say what the column is ("Qty per compressor – Macola", not "Qty/model M"); no abbreviations management wouldn't know. Headers and data are in normal case. The sheets people edit and feed back into the next run ('Unit map', 'Cross-reference', 'Overrides') keep their short headers so existing edits still read back. The code keeps short internal names; `sheets.py` maps them to labels and back, and every reader (`pipeline`, `overrides`, `validation`) reads both this layout and older reports.
- **Status colours:** strong red `FF6F6F` (High), orange `FFB347` (Review), green `8FD18F` (Match), even though they aren't BITZER shades; grey for group rows and other-model lines. Colour is always paired with a written status ("High", "Review", "Match" or the status text) so the report works printed in black and white.
- **Font:** Tahoma; at least 10 pt for data, 11 pt bold for headers on grey `D9D9D9`. Header text wraps instead of shrinking.
- **Logo:** the same `src/bom_compare/ui/assets/bitzer_logo.png` the form uses (the build already ships it), placed with Pillow. If the file or Pillow is missing the report is written without it (no error).
- **Validation status:** the Summary shows a red "Not validated: not for management" banner (green "Validated" with the sign-off once plan 9.4 is passed), and every printed page carries "Draft – not validated" or "Validated" in its header.

## jacob, 2026-12-03 (model names)

**Model names match only exactly.** `4HTEU-15` is NOT the same model as `4HTE-15`, and `4HTE-15L` is not `4HTE-15`. Before comparing, only spaces, dashes and the SAP suffix `K` are removed (`4HTE-15K` = `4HTE-15`, `4JTEU-15LK` = `4JTEU-15L`). This replaces the earlier "trailing U is ignored" rule. Any SAP housing phantom naming a different model is an "Other-model phantom (order issue)".

**Model equivalences table.** The Run info sheet ends with an editable "Model equivalences" table ("Model on the SAP order" | "Same model as"), empty by default. A pair typed there is read back when that report is given as the previous report, makes the named model count as this model, and is carried forward into the new report. Run info lists the pairs used.

**Other-model phantoms still get Layer 2 content matching.** They stay out of the part comparison and keep their High order-issue finding, but their contents are compared with this model's groups. When one shares at least half of its parts with a Macola group (the closest one is used; e.g. SAP "Housing 4HTEU-20L" vs Macola 30807235 GRP,HSG,4HTE-15, all but the screw), it gets:
- an extra Group map row with status "Other-model phantom with contents matching this model's group" and the differences, next to that Macola group's normal row (which is not replaced);
- its own finding on 'Anomalies' with the same name, severity **Review** (the phantom already carries a High order-issue finding).
Built in `order_issues.py` (names, equivalences) and `groups.other_model_group_matches`.

## Fixes from the real 4HTE-15-2NU-0K rerun (2026-12-03, after PR #26)

- **Empty-phantom twin lookup searches every SAP line**, including lines under other-model phantoms (which stay out of the comparison). Empty shaft phantom 30809163 is High "Empty phantom on a physical part" again: its twin 30111860 sits only under other-model housings. Applies to 'Anomalies' and the Group map.
- **"Same group type repeated"** leaves out other-model phantoms and inactive lines. The group type is the description's leading words up to the first word holding a digit, so "Housing parts" and "Housing cover" are not counted as housings ("Housing 4HTE-15" and "Housing 4HTE-15 D34" are).
- **Inactive Macola lines** no longer raise "Quantity 0", "Phantom signals disagree" or "Same group type repeated"; they are listed once as inactive.
- **Contents match threshold:** an other-model phantom gets the contents-matching finding only when it shares at least 50% of the larger group's part numbers with a Macola group (same rule as Layer 2's "similar contents"). Housings below that, such as the three 4FTEU-30L ones, get none.

## jacob, 2026-12-03 (evening): review of the first real report (4HTE, 12:19 run)

Goal: the report reads as findings, not noise. Built in `parttypes.py`, `findings.py`, `matching.py`, `report.py`.

**0. Raw data is never changed in the export.** Every part number and description appears exactly as Macola or SAP gives it (surrounding spaces trimmed; the Macola description is desc_1 and desc_2 joined by a space). Cleaning (dashes, leading zeros, prefixes, abbreviations) is for matching only. Derived values have their own labelled columns: "Part number (matching key)", "Part type (read from the description)", "Replaced by (read from the description)". The Anomalies key column is now labelled "Part number (matching key)", and suggestions on 'Unmatched parts' show the other system's number as given. A test checks every number and description on the report sheets against the input.

**1. Empty-phantom pairs.** An empty SAP phantom whose description, or known part type (not group, housing or packaging), matches a part that is only in Macola is ONE row on 'Parts compared': "In SAP only as an empty phantom" (High), listing both numbers and both line sets.

**2. Kits.** When a Macola group/kit (or stocked subassembly) is a single part in SAP (Group map "Type differs", SAP single part), its Macola contents are "Inside SAP kit (contents not in export)" (Review; the Note names the SAP kit number) instead of Missing in SAP, and the SAP kit line is "Kit in SAP, group in Macola" (Review) instead of Missing in Macola. The Summary counts them.

**3. Packaging.** Boxes (not terminal boxes), skids, bags, crates and packaging/shipping labels get category "Packaging"; the Summary shows "Packaging not on SAP order: n". Still listed, still High.

**4. Suggestions by part type.** Editable sheets "Part types" and "Abbreviations" (seeded from part_types_seed.csv / abbreviations_seed.csv, read back from the previous report like the Unit map). Before reading the type: obsolete/replaced prefixes and purchasing notes (VMI, MOQ, ORDER ROLLS ONLY) are stripped. Macola-style text (no lower-case letters, which also covers SAP's US-created 300004xxx / 500006xxx items) is read noun-first, the longest comma-token pattern winning (PLT,VLV = valve plate, KIT,GSKT = gasket, BRNG,CVR = cover, BOX,TERM = terminal box). SAP English is read by the longest pattern at the start, then the first known noun; a description ending in "parts" is a group. Spec overrides win (DIN 7603 = sealing ring). Specs read: bore D30/D34/D38/D41, metric and inch threads (M24X1.5, 3/8-24 UNF, NPTF), DIN/ISO numbers, sizes (A10X16X2), CRII variant, HP.
- Same type: suggested; High with same qty/unit and a shared spec, Medium with one of them, else Low. A conflicting spec (D34 vs D38) blocks the suggestion.
- Different known types: never suggested. When they sit in the same position (left over in one matched group pair) and share qty/unit or a spec, a High finding "Different part type in the same position" names both parts and the shared spec.
- Unknown type: the old letter-similarity rule, with abbreviations written out first, Low at best. Groups are never suggested.
- Run info lists description words found in neither sheet, most frequent first.

**5. Obsolete by description (BITZER US Macola practice).** "OBS-REPLACED BY ...", "REPLACED BY ...", "RPLCD BY ...", "OBS- USE ...", "OBS,SCRAP" / leading "OBS" mark a line obsolete even when Macola's flags and dates say active: "Obsolete by description only" (Review). The replacement number(s) go to "Replaced by (read from the description)" (a trailing "-2K" style suffix is also tried without it). "REPLACES" / "RPLCS" / "RPLS" only record a link (Note), never obsolete.
- Old and replacement both active on the BOM: "Old and replacement both on BOM" (High); only the replacement is compared (the old part's row is "Replaced in Macola (old part, not compared)", Review) unless the Overrides sheet has the old part with "Compare old part" = Y.
- SAP carries the old part instead of the replacement: the old part's row is "SAP uses a superseded part" (High) with both numbers; the replacement's row is "Replacement not in SAP (SAP uses the old part)" (Review), so the issue is one High row.
- SAP carries the replacement while Macola has only the old part: one row joining both, judged as a normal comparison (Match / Converted match / Qty differs) with a note.
- The old generic "'REPLACED BY' item" anomaly is replaced by these.

**6. Main findings** section at the top of the Summary, by theme with severity, count and example numbers: this model's own phantoms empty in SAP (with the other-model housings that share its parts); empty phantoms on physical parts; kits; packaging not on SAP order; superseded parts used in SAP; old and replacement both on the BOM; different part type in the same position; quantity differences; unit problems; other parts in one system only.

Choices made by Claude, open to change: the seeds are kept inline in `seeds.py` (no extra files for the build); kit and replaced-old-part rows are Review; the SAP kit line gets its own status.

**Main findings fixes (laptop rerun after PR #30, 2026-12-03).**
- Packaging: a part is packaging when its part type is Packaging (box, skid, bag), when it is a label that says shipping / packaging / carton / crate / pallet / skid, or, with no known part type, when the description has one of those words. A bare "BOX" only counts through the part type, so terminal-box gaskets and product labels are not packaging.
- Each empty phantom counts in one theme: "Empty phantoms on physical parts" wins over "own phantoms empty", and its count equals the number of those anomalies.
- Other-model housings that hold this model's group contents are a separate "Shares its parts" line under "own phantoms empty".
- Unit problems count each part once (a unit-mismatch row and a unit-change finding on the same part).

## Empty-phantom pair note (laptop rerun, 2026-12-03)
- The note on "Empty phantoms on physical parts" said "9 of them shown on 'Parts compared'" under a count of 8. The 9 counted every empty-phantom pair row, including phantoms in the "own phantoms empty" theme (for example a piston phantom paired with 302700-43).
- Each theme's note now counts only its own phantoms: "N of these M paired on 'Parts compared' with a Macola part (one row each, status 'In SAP only as an empty phantom')".

## Macola server name in the repo; zero-setup for coworkers (jacob, 2026-12-03)
**Decision (jacob):** the Macola server name and database may be in the code. The repo is private and the
connection uses Windows authentication, so no credentials exist. Passwords, credentials and real BOM
exports/reports still never go in the repo. This replaces the earlier rule that server names stay out of the repo.

Built from it (v0.9.1):
- **Built-in defaults** in `macola_sql.py`: server `BITZERSQL`, database `010`, Windows authentication,
  read-only (`ApplicationIntent=ReadOnly`, pyodbc `readonly=True`, SELECT only). No settings file is needed.
- **Settings order:** `config.local.ini` next to `BOMCompare.exe` or in the repository folder (optional
  override, for example if the server ever changes; only the keys it sets are overridden) → built-in defaults.
  The banner and Run info show "Settings: built-in" or "Settings: config.local.ini". The current folder is
  no longer searched. `config.example.ini` stays only as an example of the optional override.
- **ODBC driver:** no setting needed. The newest installed driver from `pyodbc.drivers()` is used:
  ODBC Driver 18, 17, 13 for SQL Server (any "ODBC Driver N for SQL Server", highest N), then the
  "SQL Server" driver that ships with Windows. A driver named in `config.local.ini` is used if installed.
  With Driver 18, `Encrypt=yes;TrustServerCertificate=yes` is added so it connects to the internal server
  (Driver 18 checks certificates by default). Run info shows the driver used.
- **Red banner in plain language:** can't reach the server (BITZER network/VPN); no read access to
  database 010 ("Ask IT to give your Windows login read access to Macola database 010"); no SQL Server driver
  found. The same sentences appear when a live search or run fails.
- **Coworker setup** (README_BOMCompare.txt, SOP): download the zip, save to Documents, Unblock, Extract All,
  double-click BOMCompare.exe, green = ready / red = follow the message. The override is mentioned only in a
  short "For Jacob / IT" section.
- Supersedes D1 above: the app no longer needs `config.local.ini` at all; when present it is read next to the exe.

## Hand check of 4HTE-15-2NU-0K (Jacob, 2026-12-03; applied 2026-12-04)

### Answers
- **Likely (boss to confirm):** piston 302700-43 and connecting rod 302114-51, 4 each, are correct for
  4HTE-15-2NU-0K. SAP's piston phantom 30809169 is empty, so SAP has no piston or rod for this model. A complete
  piston phantom would normally also hold the wrist (piston) pin; the empty-piston finding says so.
- **Confirmed:** the CO2 model needs check valve 361204-03 ("MOD FOR CO2"). SAP uses 36120401, which Macola
  obsoleted. Jacob gives the reason as a US-specific part. The tool never infers that reason itself.
- **Likely:** paint. Macola's 0.085 gal is likely correct. SAP's 1 GAL under a 0.328 KG top-coat phantom is a finding to verify.
- **Confirmed:** INT = Kriwan SE-B motor protection module (Abbreviations: confidence high).
- **Confirmed:** 2T.2N in a description refers to the compressor models 2T.2 / 2N.2 (Abbreviations).
- **Confirmed:** strainer 36200101 (Macola) and suction gas filter 36201003 (SAP) are DIFFERENT parts, so both stay
  findings. The Macola strainer's description names other models (2T.2N); check that it is the right strainer for this model.

### Still to verify (Run info, "Open hand-check items", shown for 4HTE-15-2NU-0K only)
- M10x30 screw counts: SHC 380306-32, 2 vs 14; HHC 380156-06, 28 vs 30.
- Is Macola PLT,INSUL the same part as SAP "Insulating foil without any text" 37590405? (Likely yes.)
- Meaning of OCR (PIPE,OCR) and T/P/N (skid).
- Boss to confirm: pistons, rods, wrist pin, paint quantity.

### Changes
1. **Obsolete parts.** The tool reports only what the data proves and never says why a part was obsoleted.
   - **Case A.** SAP has a part that is obsolete in Macola (by flag, end date or description), and its replacement is active
     on the Macola BOM. The finding is "SAP uses a part obsolete in Macola" (High), with the note "SAP uses a part
     that's obsolete in Macola; Macola uses X. Verify which part BITZER US should use." The note also says how the
     replacement was linked. The links are tried in this order:
     1. REPLACED BY / USE in the old part's description.
     2. REPLACES in the replacement's description.
     3. "Linked on the BOM": the one active line under the same Macola parent that starts on the day the old line ended.
     4. The one Macola-only part under the same parent with the same 6-digit base number.

     The laptop rerun should confirm which link connects 36120401 to 361204-03.
   - **Case B.** No replacement is on the Macola BOM. The finding is "SAP carries a part Macola dropped" (Review),
     with the note "... (no replacement on the Macola BOM). Verify whether it's still needed."
   - **Case C.** SAP has the replacement. It is counted as a match, with the note "old part X obsolete in Macola".
   - **"Reason (Jacob)" column on 'Parts compared'.** It has a drop-down: US-specific part / Simple supersession /
     Design change / Other. It is blank by default, is read back from the previous report by part number, and is
     shown in the note as given.
   - **"US-specific parts" sheet (editable: part number, note).** It is seeded with 361204-03. A finding says
     "BITZER US uses a US-specific part (X)" only when the Macola replacement is on this list.
   - **Main findings theme "SAP uses a part obsolete in Macola".** It shows the A and B counts and replaces the
     "Superseded parts" theme. A "Findings for SAP team" sheet does not exist yet; when one is added, it uses the same theme.
2. **Packaging.** Boxes, skids, bags and shipping or field labels move from 'Parts compared' and 'Discrepancies' to
   their own sheet, 'Packaging (separate review)', with severity Review. SAP likely keeps packaging on separate BOMs;
   that structure is not yet confirmed. The Summary shows "Packaging lines for separate review: n" in Main findings and
   under the parts table, and these lines are not in the High totals. This supersedes the earlier "Packaging not on SAP
   order: n" wording. The no-drop checks count the packaging sheet together with 'Parts compared'.
3. **"Rejected matches" sheet (editable: Macola part, SAP part, reason).** It is read back from the previous report.
   A rejected pair is never proposed, suggested or paired again. It is seeded with 36200101 / 36201003 and
   36111408 / 36611421 (pressure relief valve vs sealing screw).
4. **Empty piston phantom.** The note says that the phantom would normally hold the piston, the connecting rod and the wrist pin.
5. **Abbreviations.** INT is now high confidence; 2T.2N is added; OCR and T/P/N stay open. When a previous report
   still has the old, unchanged seed rows, they are upgraded. Rows Jacob edited are kept as written.

## Findings for SAP team sheet (jacob, 2026-12-04)
- New sheet right after Summary: one row per issue (not per part) for the SAP team. Columns: Issue no., Theme,
  What's wrong, Evidence (part numbers, both quantities and units, SAP order path), Suggested check or fix,
  Severity, Status (Open / Confirmed / Not an issue, drop-down), Reason (Jacob), Notes, Issue key.
- Themes, in this order: this model's own phantoms empty while other-model housings carry its parts; other-model
  phantom on the SAP order; empty phantoms on physical parts; kits single-part in SAP; SAP uses a part obsolete in
  Macola (case A High, case B Review); different part type in the same position; quantity differences; unit
  problems; parts in one system only; one "Packaging for separate review" row (packaging stays on its own sheet).
  "Other-model phantom on the SAP order" and "Parts in one system only" were added by Claude so no SAP-side
  finding from the Summary is missing; the Macola-only finding "Old and replacement both on the Macola BOM" is left off.
- Status, Reason and Notes are read back from the previous report, matched on "Issue key" (theme + part numbers,
  stable across runs). New issues start as Open. An answered issue that a later run no longer finds stays at the
  bottom as "No longer found in this run." so no answer is lost. For obsolete-part issues, a reason already given
  on 'Parts compared' fills Reason when this sheet has none.
- Code: `sap_findings.py`; the sheet keeps its plain headers (it is an editable sheet).

## Direction change: SAP super BOMs and variants (Jacob, 2026-12-04)

The tool's purpose expands: help set up and verify SAP super BOMs and their variants (configured
materials) against Macola, including class/characteristic mapping, and recommend correct changes.
**The tool never writes to SAP.** It produces findings and proposed changes for people to approve, test in
QR3, then apply in PR3. One PR at a time, automerge.

### Facts (Jacob, 2026-12-04)
- **100036126 (4HTE-15K)** is a configured material (material variant) allocated to configurable material
  **100023199** "reciprocating comp., semi-hermetic CKHE4" (plant 6010, usage 1, alternative 1). Its BOM is
  100023199's super BOM resolved by its characteristic values. CS03 on a configured material gives message
  29076 ("BOM can only be displayed via configurable material").
- **Change 500000037826** ("Update Piston BoM's in BUS", copied from SKZ, valid 08/01/2026, created 08/04/2026
  by I00012, 3,143 objects) added items 2120–2230 to 100023199: 12 housing phantoms (D30/D34/D38/D41 ×
  none/1xCRII/2xCRII) with **no object dependency** (OD unchecked), while items loaded 07/01/2026 by change
  500000037576 (e.g. 2090–2110) have OD. The same change ended all items of 4HTE's own phantoms
  30809143/30809169/30809163, replaced 36120403 with 36120401 and 38090213 with 38090201 (both obsolete in
  Macola), and converted many German parts to BITZER US parts. Result: CS12 and production order 23534566
  explode all 12 housings (12 housings, 48 pistons, 12 shafts per compressor).
- A plain CS12 of a configurable material ignores configuration (lists every option); it is not "what gets built".
- The SAP BOM setup is believed to be the same across all compressor families (configurable material + super
  BOM + selection rules + configured materials).

### SAP corrections in progress
- **Material 100002305:** we are working with the SAP team to correct its master BOM. When Jacob sends
  exports for 100002305, compare before and after the correction to verify the fix (two-date comparison:
  `python -m bom_compare --cs12-before <before> --cs12-after <after>`).

### Family-agnostic rules (apply to everything below)
- No family, material number, characteristic name or value is hard-coded. A family is selected by its
  configurable material number (e.g. 100023199 for CKHE4); everything else is read from exports or editable
  tables. A test (`tests/test_cs12.py::test_no_family_hard_coded_in_new_modules`) checks the new modules.
- Characteristics and values come from the family's class (loaded per family). The resolver and rule
  recommender (phase B/C) work with whatever characteristics a family has.
- Per-family "Model mapping" table (Macola model ↔ SAP configured material ↔ configurable material), editable
  and read back via the previous report. Mappings are proposed automatically (description and part overlap)
  for Jacob to confirm. (Phase B, see `docs/design_configuration.md`.)
- Part types and abbreviations stay editable, with a per-family section allowed. Run info lists unmatched
  description words per family. (Phase B.)
- Non-configurable materials (no allocation to a configurable material) fall back to the simple BOM comparison.
- Tests: a second synthetic family with different characteristic names (a screw family with "Volume ratio"
  and "Slide valve") runs through the same code unchanged.

### Phase A (built 2026-12-04)
1. **CS12 loader** (`cs12_loader.py`) from the real export layout: header block rows 1–5 (Material,
   Plant/Usage/Alt., Description, Base Qty, Reqd Qty), column headers on row 8 (Explosion level ... Sort
   String). The header row is found by its "Explosion level" cell. Explosion level ".1", "..2" gives the
   level; the tree is built from level order. Quantities are divided by Base Qty. Special procurement 50 =
   phantom. `--sap` accepts a CS12 export as well as a production-order RawData export (detected
   automatically). Rule 0: the sheet is copied as read, the rows from the header row down to
   'SAP export (raw)' and the header block to 'SAP header (raw)'. Synthetic fixture `tests/fixtures/cs12_boms.py`
   copies the exact layout.
2. **Two-date comparison** (`cs12_compare.py`, `change_report.py`): two CS12 exports of the same material.
   Lines ended, added, changed (and re-issued: same content, new item record) are matched by parent path +
   item number, each with change number from/to and dates. Finding "Phantom emptied by change <no.> on
   <date>" (High) when every item of a phantom ended on the same date by the same change. The Summary groups
   everything by change number. The earlier explosion (date given, else a date in the file name) is "before".
   Works for before/after checks of a correction (100002305). CLI: `--cs12-before`, `--cs12-after`,
   `--date-before`, `--date-after`.
3. **Configured vs configurable** (`configuration.py`): form fields and CLI `--configurable` / `--configured`.
   A plain explosion of a configurable material (the export's material is the configurable material named, or
   the export carries object dependencies) says on Run info and the Summary: "All options listed; not what a
   variant gets."
4. **Optional item without selection rule** (High): when the export has an object-dependency column, items on
   the configurable material's own BOM (level 1) that look optional (a phantom, or one of several items of the
   same type such as housings of different bores) and have no OD. Column mapping to be confirmed (questions.md
   P4); synthetic fixture until a real export arrives. "Items only some Macola models use" needs several Macola
   models of the family and is phase B; with one model the detail says whether this model uses the item.
5. Laptop run on the two real CS12 exports of 100036126 (07/15/2026 and 12/04/2026), checked against
   SAP_100036126_CS12_Jul-vs-Dec_comparison.xlsx: a separate later step, arranged by the coordinator.

### Phase B/C: design only (`docs/design_configuration.md`), not built until Jacob sends real exports.

## Other-model and variant groups without procurement 50 (Jacob, 2026-12-04)

### Finding (real run, 4PE-12-2NU-0D vs SAP 100035061, v0.9.4)
The tool missed the main cause. Change 500000037826 (valid from 08/01/2026) added 8 groups to the family
BOM with no selection rules: items 2390–2490, 300004966–300004973 "Reman Housing 4NE-14 / 4NE-20 / 4PE-12 /
4PE-15 / 4TE-12 / 4TE-9 / 4VE-10 / 4VE-7", each holding a "Reman Housing R1 <model>" subgroup (300004808 …
300004834) with pistons, rods, valve plates and screws. They have Assembly = X but no special procurement
50, so v0.9.4 treated them as ordinary assemblies and reported their contents as 28 quantity differences and
about 58 parts missing in Macola.

### Rules (built in v0.9.5, `order_issues.py`)
1. **No procurement 50 needed.** Any group or assembly (a phantom, or any line with components under it) whose
   description names a model is checked against the compared model exactly like other-model phantoms (exact
   model names, Model equivalences table). A leaf part naming a model is not a group and is not flagged.
   Names only other models → **"Other-model group on the SAP BOM"**: one High finding per group, contents
   moved out of Discrepancies, line counts kept. A procurement-50 phantom keeps its name "Other-model
   phantom (order issue)".
2. **Same model, different kind** → **"Variant group without selection rule: <description>"** (High), shown
   separately, contents also moved out. Claude's rule for "different kind" (Jacob may refine it), all of:
   - the SAP export is a master/family BOM (CS12); on a production order the order already chose the variant;
   - the same kind of group (description without the model name, e.g. "REMAN HOUSING") exists on the BOM for
     another model, so it is one of a per-model set;
   - its description has a word no Macola line of this model has (abbreviations written out, HSG = housing),
     e.g. "Reman";
   - it has no object dependency when the export shows one.
3. Each such finding shows the **change number and valid-from** of the group. Summary (Main findings, order
   issues section) and Run info: **"Groups added by change <no.> on <date>: n"**.
4. A Layer 1 quantity row that matches once the groups are left out (SAP minus groups = Macola, same unit,
   EA = PC) is relabelled **"Qty differs (explained by <n> groups without rules)"** (Review). SAP qty and
   Difference include the groups, the note names them, the group finding lists the parts, and the row is not
   on Discrepancies or the Findings for SAP team quantity theme. Summary: "Quantity differences explained by
   groups without rules". The line check accepts SAP qty − Difference = sum of the compared lines.
5. Tests: `tests/test_model_groups.py` with the synthetic fixture `tests/fixtures/reman_groups.py`, which copies
   the structure (three invented models, one change, Assembly = X, no procurement 50, R1 subgroups).

## Accuracy fixes from the 4PE-12-2NU-0D vs 100035061 review (Jacob, 2026-12-04, v0.9.6)

1. **CS12 quantities are per parent** (critical). "Component quantity" is per one parent, not a cumulative
   total, so flattening multiplies down the path as for Macola: level 1 = quantity / Base Qty, deeper =
   parent's extended quantity x quantity (30805387 > 30227384 qty 2 > conrod 30213102 qty 1 = 2 per
   compressor). Production-order (RawData) quantities stay as they are (already totals for the order).
   Run info "SAP quantity basis" says which kind was used. Rerun check: without the reman/variant groups,
   conrods 302131-02 total 4 = Macola 4, piston disks 375909-01 total 8 = Macola 8.
2. **Model names in descriptions.**
   - Ranges ("4VC-…to 4NC-12.2", "4VC..4NC-12", "4VE-7 TO 4NE-20") cover a series. Claude's ordering rule
     (Jacob may refine): same cylinder count (leading digit) at both ends; the compared model is inside when
     the first family letter lies between the two end letters (V…N covers V, T, P, N), and at an end letter
     the size decides. Inside → this model (compared normally). Outside → other model. Ends with a different
     cylinder count → order unknown: "Model range – check" (Review), contents compared normally.
   - A token is a compressor model only if it fits the family's pattern: when the compared model starts with
     a digit (4PE-12, 4HTEU-20L), only digit + letters + '-' + number counts. "VGA-110A" is a terminal type.
   - Rerun check: 30800700 (housing cover 4VC…4NC-12.2) and 30800263 (terminal VGA-110A) compared normally;
     345506-23, 372422-03, 375904-05/-08, 380340-18 no longer missing in SAP.
3. **All reman groups.** Jacob confirmed (2026-12-04) the reman groups are on the CE4 series BOM because
   their dependencies have not been added yet. All 17 in this pair must be caught: housings
   300004966–300004973, heads 300004837/300004838, housing covers 300004839/300004840, valves
   300084250/300084252/300004806/300004843/300004844 (change 500000037826, 08/01/2026). Rule added: on a
   CS12 BOM, once groups without rules are found, any other line added by the same change number and
   valid-from whose description has the word that marked them and that Macola doesn't have (e.g. "Reman")
   is one of them too, with or without a model name (other model → other-model group, else variant group),
   unless it has an object dependency.
4. **Packaging.** Everything inside a Macola packaging group (description starting "GRP,PKG" or "GRP,PCKG",
   e.g. 099-0006-00), at any depth, is packaging (bolts, nuts, washers, labels): moved to "Packaging
   (separate review)" when all of a part's Macola lines are inside such a group.
5. **Label cross-reference suggestions** (High, Jacob confirms on Cross-reference): 963-7000-03 ↔ 500070631,
   996-0023-01 ↔ 500070646, 996-0001-01 ↔ 500070639; and any SAP 5000xxxxx item whose description equals a
   Macola description word for word (spacing and case ignored; only when exactly one Macola part fits).

Tests: `tests/test_model_groups.py`, synthetic fixture `tests/fixtures/reman_groups.py` (invented 7QE-12 family).

## Corrections workbook (Jacob, 2026-12-04)

The report listed symptoms, not causes. A short **Corrections** workbook is now the main output
(`<model>_CORRECTIONS_<date>.xlsx`, `corrections.py`); today's report is the **Details** workbook, unchanged.

1. **Difference lines** = every row of 'Parts compared' and 'Packaging (separate review)' that is not a Match or a
   Converted match, plus every part line (no components) under an SAP group left out of the comparison (other-model
   phantoms/groups, variant and reman groups without selection rule). Converted matches count as matching; the
   "<n> parts match" row says how many needed a unit conversion.
2. **Root-cause order** (each line to at most one cause, first that fits): a. groups without selection rules (one
   correction per change number that added them, one per group without a change number; their quantity rows too);
   b. emptied phantoms (SAP phantom with no components where Macola has the parts under the same group number or the
   Group-map pair); c. kits; d. renumbered parts (confirmed cross-reference or High-confidence suggestion, both rows);
   e. packaging (one correction); f. superseded / obsolete (cases A/B, Macola old-and-replacement); g. unit problems
   (one per part); h. everything left, listed one by one as "remaining for review".
   The run stops if a difference line is not explained exactly once.
3. **Sheets**: 'Corrections' (model, SAP material, date, tool version, validation status and the summary sentence on
   top; columns #, What to change in SAP, Why, Clears, Severity, Status, Notes, **Key**; last row "<n> parts match")
   and 'Evidence' (lines per correction #, with SAP path and change number). Sorted by Clears, then cause order.
   Key is an added column: Status (Open / Done / Not an issue) and Notes are read back by it from the previous
   Corrections file (pick it as the previous report, or `--previous-corrections` next to a Details report). An
   answered correction that is not found any more stays at the bottom, "No longer found in this run".
4. **Output option**: "Corrections only" (form and command-line default) / "Corrections + details". With
   Corrections only, the Details workbook is still written to a temporary folder so the plan 9.4.4 line check runs,
   then deleted. `RunOptions.output` defaults to "both" so existing callers keep the Details workbook at `out`.

## Other-model false positive (Jacob, 2026-12-04, v0.9.6 rerun)

34362021 "Motor fixing 4VC-10.2,4PC-10.2,4NC-20." was flagged as an other-model group, but Macola has the same group
343620-21 on 4PE-12-2NU-0D, so its 5 parts showed falsely as missing in SAP. Rules (`order_issues`):
- a group whose number (matching key) is on the compared model's Macola BOM is never classified as other-model or
  variant; it is compared normally;
- on a master BOM (CS12), groups from the original load are never classified: the original load is the change number
  with the earliest valid-from date when the BOM has at least two dated change numbers (500000037576, 07/01/2026, on
  the 4PE-12 BOM); only groups added later (e.g. 500000037826) are judged. Jacob's override: questions.md C7.

## CS12 open questions P3–P5 approved (Jacob, 2026-12-04)
Moved here from `docs/questions.md`; approved as chosen.

- **P3. CS12 quantities.** Level-1 quantities are divided by Base Qty, with a Run info warning when Reqd Qty
  differs from Base Qty (CS12 shows quantities for the Reqd Qty entered). Deeper levels are per parent and are
  multiplied down the path (v0.9.6, "Accuracy fixes" above).
- **P4. Object-dependency column.** The loader accepts a column headed "Object dependency", "Object dependencies",
  "Obj. dependency", "Dependency", "Selection condition" or "OD"; blank, "-", "N", "No", "0" or "False" = no
  dependency, anything else (X or a dependency name) = has one. The names are fixed to the real header once the
  first real export with that column arrives.
- **P5. Two-date matching key.** Lines are matched on parent path (part numbers of the parents) + item number; a
  renumbered phantom's items show as ended and added. **Addition (Jacob):** when the same parent + item number
  appears twice (e.g. an ended line and its replacement), valid-from tells them apart. Matching passes, most
  specific first: path + item + component + valid-from, path + item + component, path + item + valid-from,
  path + item; within a key, records pair in valid-from order (`cs12_compare.match_items`).

## Releases (Jacob, 2026-12-04)
No release yet. The next release comes after the Corrections workbook is merged.


## Corrections rows combined (Jacob's review of the first Corrections file, 2026-12-04)

Layout kept. Rows that are one problem become one row, so each row is one decision for the SAP team:
1. **Replacement pairs** (renumbered, Review): Macola has the new number ("REPLACES <old>" on the new line,
   "REPLACED BY <new>" on the old one, or a confirmed cross-reference), SAP has the old number (and maybe some of the
   new), and SAP's quantities add up to Macola's: "Part-number change, quantity matches (Macola 7 = SAP 3 × new +
   4 × old in kit K). Replace old with new in K, or accept the old number." When they don't add up the rows stay apart.
2. **Quantities of one group** (High): two or more quantity differences whose lines sit under the same SAP phantom and
   the same Macola group: one row naming every part ("SAP group has half of Macola's quantities: one … set missing in
   SAP, or one extra in Macola" when every ratio is 1/2; twice / same factor / mixed worded to fit).
3. **Paint** (High, assigned right after groups without rules): every paint line (part type paint / primer / hardener)
   in one row; gallons compared when both sides have GA/GAL (obsolete-by-description Macola paint included); SAP-only
   hardeners and primer listed as "SAP 2-part system; Macola 1-part (DTM) paint".
4. **No action needed (Macola leftovers)** (Info, own section at the end): Macola-only lines whose description says
   obsolete, and placeholder groups whose description says EMPTY PHANTOM or NO SELECTION. The summary sentence counts
   them separately ("…; 2 need no action (Macola leftovers); …").
5. Quantity wording "from 3 to 4"; units only when they really differ (PC = EA, GA = GAL).
6. A renumbered pair with a quantity difference whose SAP part is in several places says where ("inside …"), since
   the difference may be a misplaced part rather than a count.
Evidence lists every line of a combined row; a line with two numbers shows "Macola / SAP".

## v0.9.8: Diego's comparisons, model list, two-date status (Jacob, 2026-12-07)

From jacob's spec (items a–f) and validation results 2 and 3 (items g–q); details in `docs/VALIDATION.md` step 2b.
Paint: BITZER US uses 1-part paint only, so the paint row says remove the hardeners and the primer phantom and set
the top coat to the US paint and quantity (jacob). Choices made while building, for jacob to confirm:
- **Since previous export** is its own column (New / Still open / Fixed since <date>), next to the existing
  Status (Open / Done) that people edit, instead of a second "Status" column.
- **Duplicate in SAP** (item c) fires only when one SAP group's quantity equals SAP's surplus over Macola, so a
  plain quantity difference (screw 18 vs 17) is not called a duplicate.
- **CO2** (item p): a model is non-CO2 when neither the SAP header description, the model name nor a Macola
  "MOD FOR CO2" line says CO2.
- **Keys across reclassified rows**: a row whose kind changed between versions (for example a kit row that is now
  a manufacturing-step leftover) keeps its earlier Key as an alias, so it reads as Still open, not Fixed.
- **Packaging partners** (item o): a SAP part whose confirmed or High cross-reference partner is a Macola
  packaging part is packaging too. The paint group 099-9999-84 is not packaging.
- **Family findings** read the other models' Corrections files from the output folder (and folders below it) by
  default, or from `--family-folder`. No other files found = no Family findings sheet.
- **Model list** (item a) is a setting: `--model-list`, the `[model_list]` section of config.local.ini, or the
  newest .xlsx in `local\` with a Tabelle1 sheet. It only fills the SAP material when none was given, and Run info
  says where the value came from.
- **Validation measure**: Diego's flags caught / mislabelled / missed, contradictions, tool-only to confirm. The
  part count is an appendix (`python -m bom_compare.diego_check`).


## Replacement direction in the Side by side (jacob, 2026-12-14, v0.9.13)
- Macola's "X REPLACES Y" / "Y OBS-REPLACED BY X" pairs the two numbers on one row, but direction matters.
- Macola on the old number Y, SAP on the new number X: Explained (green), counted as one part in the totals.
- Macola on the replacement X, SAP still on the old number Y (real case: SAP kit 37283104 holds 37270401,
  Macola kit 372831-04 holds 372704-11 "REPLACES 372704-01"): Check (orange), never green. SAP shows them as
  two materials, but they may still be the same physical part, so a person confirms; if yes, change the kit
  to the new number on the master BOM. The totals keep the two numbers apart (37270411: Macola 7, SAP 3).

## Side by side: machining / raw-casting lines (jacob 2026-12-14)
Macola lists some purchased finished parts (e.g. 305235-01, 302371-25, 301115-01) with child lines for
machining labour and the raw casting; SAP correctly lists the finished part as one part. In the Side by side
such a Macola child line is green Explained ("Macola machining/raw-casting step ... Acceptable.") only when
ALL hold: the Macola parent is paired by number with a SAP part that has no contents, and either
(a) child number = parent number + "-X" and the description has MACH / MACHINING, or
(b) child number = parent number with the first digit changed to 5 (any 2-digit suffix, e.g. 505235-00,
502371-50) and the description has RAW / CSTG / CASTING.
Everything else inside a SAP single-part kit is judged by the assembly rule below. The note names the pattern that fired. Summary
shows "Explained: machining/raw lines". Patterns: constants under "Rule 5" in src/bom_compare/simple.py.

## Side by side: assemblies are issued as one part (jacob 2026-12-16, replaces the 2026-12-14 "stay Check")
A SAP production-order BOM breaks down only phantoms; an assembly (Phantom item not X) is issued to
production as one part number, already assembled. So Macola lines inside an assembly that SAP lists as one
part with no contents, paired by the same number (or an explained replacement), are light green Explained:
"Part of assembly X (SAP Y). SAP issues this assembly to production as one finished part (it is not a
phantom) ... Acceptable." Summary row "Explained: assembly parts". These lines are left out of the part
totals, so the same part elsewhere (e.g. gaskets 372301-03 / 372303-02 in valve group 308000-87, also
inside kit 372822-05) is a Match with a note pointing to the assembly row. Still Check: contents of a SAP
phantom that shows no parts (SAP issues nothing for them) and of a pair matched by description only.

## Side by side: plain-language notes (jacob / Miguel 2026-12-16)
The team is new to SAP, so notes must not assume SAP knowledge. Notes from the detailed comparison are
rewritten or dropped before they are shown (rule 12, `_PLAIN` in simple.py): e.g. "N more Macola line(s)
inactive, not compared" and "Macola has more lines of this part than the other system ..." are dropped (the
inactive lines are listed at the end; totals say it in numbers). The Summary has a "Words used" list
(production-order BOM, master BOM, phantom, assembly, inactive in Macola).

## Side by side: paint drum row in liters (jacob 2026-12-16; unit rule from 2026-12-07)
The Macola "50 GA drum" row paired with SAP Top Coat stays light green Explained. Its note now shows both
original quantities and their liter values (GA / GAL -> L at 3.785, Unit map): "Macola 0.085 GA (= 0.322 L);
SAP 1 GAL (= 3.79 L) ... the amounts differ ... SAP's paint sits under a phantom counted by weight (0.295 KG)".
The amounts are NOT made equal: after conversion they still differ (0.322 L vs 3.79 L on 4PE-12), so the
note says so. KG is never converted; a KG line says the amount is not compared.
