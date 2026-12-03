# BOM Comparison Tool

Compares BITZER US **Macola** bills of material with the BOMs set up in **SAP**,
focused on phantom (group) part numbers and their breakdowns. The tool is an
independent check on the SAP implementation: nothing from the migration is
trusted by default. The plan is `BOM_Tool_Plan_v2.md` (project knowledge).

**Status:** scaffold built and tested on synthetic data only. Macola column
names are still placeholders until Phase 1 discovery confirms them. No result
goes to management before the validation gate (plan 9.4).

## What it does today
1. Reads the SAP production-order export (sheet `RawData`), strips SAP leading
   zeros, builds the phantom tree from `Order level` / `Order path`.
2. Reads a Macola multilevel BOM (the SQL query result, for now saved as CSV/XLSX).
3. **Layer 1:** flattens both BOMs through phantoms and subassemblies and compares
   quantities per one model: Match / Converted match / Unit mismatch – review /
   Qty differs / Missing in SAP / Missing in Macola.
4. Lists anomalies: empty phantoms, qty 0, "REPLACED BY", duplicate lines,
   repeated group types (e.g. 13 housings), group in one system vs single part in
   the other, unresolved SAP order paths.
5. Writes an Excel workbook: **Side by side**, Discrepancies, Anomalies,
   All lines, Unit map, Run info. Every input line appears in *All lines*, and
   the run stops if any line goes missing.

Units: EA = PC. Other units are converted only through the **Unit map** sheet
(GA→L, GAL→L, GA→GAL) and flagged. KG is never converted. Both original
quantities are always shown. Edit the Unit map sheet of a report and pass it
back with `--unit-map` on the next run.

Layer 2 (group matching), the live Macola SQL and the Windows window are later phases.

## Run it on Windows
One-time setup, in **Command Prompt** inside the repository folder:

1. `py -m venv .venv`
2. `.venv\Scripts\activate`
3. `python -m pip install -r requirements-dev.txt`

Each time:

1. `.venv\Scripts\activate`
2. Run the tests: `python -m pytest -q`
3. Try it on the synthetic sample:
   - `python tests\fixtures\make_fixture_files.py`
   - `set PYTHONPATH=src`
   - `python -m bom_compare --sap output\synthetic\TST-100-SYN_BoM_900000100_9999_20261203.xlsx --macola output\synthetic\macola_TST-100-SYN.csv --model TST-100-SYN --out output\synthetic\report.xlsx`
   - Open `output\synthetic\report.xlsx`.
4. Real files: put exports in `local\` and write reports to `output\`. Both are
   gitignored. Example:
   `python -m bom_compare --sap local\<export>.xlsx --macola local\<macola_query>.csv --model <MODEL> --out output\<MODEL>.xlsx`

Options: `--order-qty` (SAP order quantity, default 1), `--tolerance` (converted
units, default 0.02 = ±2 %), `--unit-map <previous report.xlsx>`.

## Privacy rules
- Real BOM exports, discovery output and reports never go in the repo
  (`local/`, `discovery/`, `output/`, `*.xlsx`, `*.csv` are gitignored).
- Connection settings go in `config.local.ini` (gitignored). Copy
  `config.example.ini` to start.
- Macola access is read-only. The tool never writes to Macola or SAP.

## Layout
```
src/bom_compare/
  sap_loader.py      SAP RawData -> normalized lines
  macola_loader.py   Macola query DataFrame -> normalized lines (PLACEHOLDER column names)
  units.py           Unit map, EA=PC, KG never converted
  compare.py         Layer 1 comparison
  anomalies.py       anomaly checks
  categories.py      sorting tags (packaging, paint, oil ...)
  report.py          run + no-silent-drops check + Excel output
  __main__.py        command line
tests/               pytest, synthetic fixtures in tests/fixtures/
```

## For the laptop session (after discovery)
- Update `MACOLA_COLUMNS` in `src/bom_compare/macola_loader.py` with the real
  column names and set `MACOLA_COLUMNS_CONFIRMED = True`.
- Discovery findings already built in as settings at the top of
  `macola_loader.py`, still unconfirmed: dashes are stripped from Macola item
  numbers (`MACOLA_STRIP_DASHES`), groups are manufactured + non-stocked items
  with components (map the `make_buy` and `stocked` columns), quantities may
  already be extended per compressor (`MACOLA_QTY_IS_EXTENDED`), and obsolete
  lines are kept and marked inactive (map the `obsolete` column).
- Check the SAP assumption in `sap_loader.py`: a component row with Order level L
  and Order path P belongs to the phantom row at level L-1 with the same Order
  path. Unresolved rows are kept and reported, never dropped.
- Compare the real RawData headers with `SAP_RAWDATA_HEADERS` in
  `tests/fixtures/synthetic_boms.py` (only the columns the loader uses are
  confirmed).
