# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.

## A. Discovery integration

**A1. Leading zeros on Macola numbers.** Plan 9.6.1 says strip dashes (Macola) and leading zeros (SAP). SAP never shows leading zeros on all-digit materials, so a Macola `0990-02` can only ever appear in SAP as `99002`.
Options: (a) strip leading zeros on both sides when the number is all digits after dash removal; (b) strip them on SAP only.
**Recommended: (a).** Numbers with letters (`099002102X`) keep their zeros either way. Went with (a) (`normalize.match_key`). Originals are always shown.

**A2. Which Macola signal makes a line a group (`is_phantom`).** Options: (a) either signal (rule M + N + components, or "GRP" in the description); (b) the rule only; (c) both.
**Recommended: (a)**, because disagreement is flagged anyway ("Phantom signals disagree" anomaly), so nothing is decided silently. Went with (a). `phantom_signals` holds `both`, `rule only (disagree)`, `GRP only (disagree)` or blank.

**A3. Macola unit column.** The query returns the BOM line unit (`line_uom` = `mfg_uom`) and the item master unit (`item_uom`).
**Recommended: line unit, item unit only when the line unit is blank**; a warning counts lines where they differ. Went with that. Please confirm on the laptop which one the printed report shows.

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

**C5. Sample report in the repo.** `docs/samples/sample_report_synthetic.xlsx` (fake data only) is force-added although `*.xlsx` is gitignored. Recommended: keep it as the one allowed workbook, so you can open the layout without running anything.

## D. Windows form and packaging

## E. Validation harness

## Laptop thread
