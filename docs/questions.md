# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.

## A. Discovery integration

**A1. Leading zeros on Macola numbers.** Plan 9.6.1 says strip dashes (Macola) and leading zeros (SAP). SAP never shows leading zeros on all-digit materials, so a Macola `0990-02` can only ever appear in SAP as `99002`.
Options: (a) strip leading zeros on both sides when the number is all digits after dash removal; (b) strip them on SAP only.
**Recommended: (a).** Numbers with letters (`099002102X`) keep their zeros either way. Went with (a) (`normalize.match_key`). Originals are always shown.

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

## C. Excel report and pipeline

## D. Windows form and packaging

## E. Validation harness

## Laptop thread
