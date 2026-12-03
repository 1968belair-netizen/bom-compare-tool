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

## Step 3. Known-case tests

The cases jacob found by hand are rebuilt with fake numbers in
`tests/fixtures/known_cases.py`, each with the finding the tool must report:

| Case | Expected finding | Waiting on |
|---|---|---|
| 13 housing phantoms | "Same group type repeated", 13 phantoms | |
| Empty expected phantom | "Phantom with no components" | |
| Only the empty phantom flagged | phantom with components not flagged | |
| SAP phantom linking | components under their phantom | |
| Empty phantom on a physical part | high-severity anomaly, separate from housings | Layer 2 |
| Piston subassembly vs part | "Group in one system, single part in the other" | |
| Cylinder head GRP vs single line | same | |
| M8×16 screw number difference | Missing in SAP + Missing in Macola | |
| M8×16 suggestion | suggested pair, never auto-accepted | Layer 2 |
| Same contents, different group number | Group map status | Layer 2 |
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
