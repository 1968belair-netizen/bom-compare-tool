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

## D. Windows form and packaging

## E. Validation harness

**E1. Printed-report export headers.** The real printed-report export hasn't been seen in the cloud. Options: (a) guess header aliases (level, item, description, qty, unit) and fall back to the first five columns by position; (b) require jacob to rename headers by hand; (c) wait for a sanitized header list from the laptop. **Recommended: (a) now, then (c)**: the laptop commits the export's header row (no data) to `tests/fixtures/printed_report_headers.txt` and the aliases in `validation.PRINTED_COLUMNS` get fixed. Went with (a).

**E2. Does the printed report list inactive lines?** Discovery says it carries a line-activity marker. Options: (a) compare printed lines to active SQL lines only and use inactive SQL lines to explain printed lines the live data no longer has; (b) compare against all SQL lines. **Recommended: (a)**, since the explosion matched the printed report with `active_path = 1`. Went with (a).

**E3. Lines with no dates to prove a date-driven change.** Options: (a) class them "Check: likely date-driven" and fail the gate until jacob writes the reason; (b) count them as explained. **Recommended: (a)**: the tool shouldn't explain away what it can't prove. Went with (a).

**E4. Golden file format.** Options: (a) JSON with one line per sheet row, readable in PR diffs; (b) a committed .xlsx (binary, unreadable diffs, and `*.xlsx` is gitignored). **Recommended: (a)**. Went with (a). Any PR that changes the report on purpose (A, B, C) regenerates it with `python tests/validation/regenerate_golden.py`.

**E5. Waiting known cases.** Cases for features not merged yet are `xfail(strict=True)`, so they turn into failures the moment the feature works and the marker must be removed. Options: (a) strict (forces cleanup, may surprise the merging thread); (b) non-strict (silent). **Recommended: (a)**. The thread whose merge flips a case drops its marker in the same PR, or E does right after. Went with (a).

**E6. Pipeline hook.** `validation.check_workbook_lines(path, macola, sap)` re-reads the written workbook. Options: (a) C's `pipeline.run` calls it after writing and stops on failure; (b) only the `validate report` command runs it. **Recommended: (a)**, so every real run gets both checks. Left to C; available now.

## Laptop thread
