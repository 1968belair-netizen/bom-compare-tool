# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.

## A. Discovery integration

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
