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
