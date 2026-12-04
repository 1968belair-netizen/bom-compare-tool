# BOM Comparison Tool

Compares BITZER US **Macola** bills of material with the BOMs set up in **SAP**,
focused on phantom (group) part numbers and their breakdowns. The tool is an
independent check on the SAP implementation: nothing from the migration is
trusted by default. The plan is `BOM_Tool_Plan_v2.md` (project knowledge).

**Status:** built and tested on synthetic data only. Macola column
names are still placeholders until Phase 1 discovery confirms them. No result
goes to management before the validation gate (plan 9.4).

## What it does today
1. Reads the SAP production-order export (sheet `RawData`), strips SAP leading
   zeros for matching, builds the phantom tree from `Order level` / `Order path`.
2. Reads a Macola multilevel BOM: a saved SQL query result (CSV/XLSX), or live
   read-only SQL on the work laptop once the live loader is merged.
3. **Layer 1:** flattens both BOMs through phantoms and subassemblies and compares
   quantities per one model: Match / Converted match / Unit mismatch – review /
   Qty differs / Missing in SAP / Missing in Macola.
4. Lists anomalies: empty phantoms, qty 0, "REPLACED BY", duplicate lines,
   repeated group types (e.g. 13 housings), group in one system vs single part in
   the other, unresolved SAP order paths.
5. Also reads an SAP CS12 multilevel BOM export (found by its `Explosion level`
   column; special procurement 50 = phantom), and compares two CS12 exports of one
   material on different dates (lines ended / added / changed by change number,
   "Phantom emptied by change"). It never writes to SAP or Macola.
6. Writes one Excel workbook (sample with fake data:
   `docs/samples/sample_report_synthetic.xlsx`). Every input line is accounted
   for, and the run stops without writing a report if any line goes missing.

## The workbook
| Sheet | What it shows |
|---|---|
| **Summary** | Validation status banner, counts by status and severity, other checks, top 20 findings, line checks, colour legend, links to every sheet |
| **Side by side** | Macola left, SAP right, indented by level, matched parts on the same row, original numbers and quantities from both systems |
| Parts compared | Layer 1: one row per part, flattened through groups |
| Discrepancies | Layer 1 rows that are not a plain Match (lines from other models' phantoms on the SAP order are left out and counted at the bottom) |
| Group map | Layer 2: groups matched by contents (Match, Same contents different number, Combined / Split in SAP, Type differs, Content differs) |
| Unmatched parts | Parts on one side only, with suggested matches to confirm |
| Anomalies | Data problems in either BOM, high severity first (e.g. empty phantom on a physical part, unit change across a phantom, other-model phantom on the SAP order: one High finding per phantom) |
| Inactive in Macola | Obsolete or out-of-date Macola lines (not compared); an SAP part that is inactive in Macola is marked red |
| All lines | Every input line from both systems, exactly once |
| Cross-reference, Overrides, Unit map | **You edit these** (brown headers). Pass the report back as `--previous` next run |
| Run info | Inputs, settings, line checks, warnings |

Every page prints landscape (Summary portrait), fitted to the page width, with
the model and "DRAFT – NOT VALIDATED" in the page header.

Units: EA = PC. Other units are converted only through the **Unit map** sheet
(GA→L, GAL→L, GA→GAL) and flagged. KG is never converted. Both original
quantities are always shown.

**Validation gate (plan 9.4):** every report says "NOT VALIDATED: not for
management" until the gate is signed off. Only after that, add
`--validated-by "<name> <date>"`.

## Run it on Windows
One-time setup, in **Command Prompt** inside the repository folder:

1. `py -m venv .venv`
2. `.venv\Scripts\activate`
3. `python -m pip install -r requirements-dev.txt`

Each time:

1. `.venv\Scripts\activate`
2. `set PYTHONPATH=src`
3. Run the tests: `python -m pytest -q`
4. Try it on the synthetic sample:
   - `python tests\fixtures\make_fixture_files.py`
   - `python -m bom_compare --sap output\synthetic\TST-100-SYN_BoM_900000100_9999_20261203.xlsx --macola output\synthetic\macola_TST-100-SYN.csv`
   - It prints the report name (in `output\`). Open it in Excel.
5. Real files: put exports in `local\`; reports go to `output\`. Both are
   gitignored. Examples:
   - Saved Macola query: `python -m bom_compare --sap local\<export>.xlsx --macola local\<macola_query>.csv`
   - Live Macola (laptop, no config file needed): `python -m bom_compare --sap local\<export>.xlsx --live-model 4HTE-15-2NU-0K --as-of 2026-12-03`
   - Find a model: `python -m bom_compare --search 4HTE`
   - Next run with your edits: add `--previous output\<last report>.xlsx`
   - CS12 instead of a production order: `--sap local\<cs12 export>.xlsx`, and for a family's super BOM add
     `--configurable <configurable material>` (and `--configured <variant>` when known)
   - Two CS12 exports of one material: `python -m bom_compare --cs12-before local\<earlier>.xlsx --cs12-after local\<later>.xlsx`
     (dates from the file names, or `--date-before 2026-07-15 --date-after 2026-12-04`)

Options:

| Option | Meaning |
|---|---|
| `--sap FILE` | SAP export: production order (RawData sheet) or CS12 multilevel BOM |
| `--configurable MATERIAL` / `--configured MATERIAL` | SAP configurable material (super BOM) / configured material (variant) |
| `--cs12-before FILE --cs12-after FILE` | Two-date comparison of two CS12 exports (no Macola) |
| `--macola FILE` or `--live-model MODEL` | Macola source (one of the two) |
| `--search PREFIX` | List Macola models starting with PREFIX, then stop |
| `--model NAME` | Model name for the report (default: from the SAP file name) |
| `--as-of YYYY-MM-DD` | Macola as-of date (default today) |
| `--previous REPORT` | Earlier report with edited Cross-reference / Overrides / Unit map (`--crossref` and `--unit-map` mean the same) |
| `--order-qty N` | SAP order quantity (default: from the export's RawHeader sheet, else 1) |
| `--tolerance 0.02` | Converted-unit tolerance (default ±2 %) |
| `--validated-by "..."` | Only after the 9.4 gate is signed off |
| `--out FILE_OR_FOLDER` | Where to write (default `output\`) |

Exit codes: 0 done, 1 a problem you can fix (message says what), 2 stopped
because an input line went missing (no report written).

From Python (the Windows form does this):
```python
from bom_compare.pipeline import RunOptions, run
path = run(RunOptions(sap_file="local/export.xlsx", macola_file="local/macola.csv"))
```

## Privacy rules
- Real BOM exports, discovery output and reports never go in the repo
  (`local/`, `discovery/`, `output/`, `*.xlsx`, `*.csv` are gitignored).
  Passwords and credentials never go in the repo either.
- The Macola server name and database **are** in the code (jacob's decision,
  2026-12-03; private repo, Windows authentication, so no credentials exist).
- Macola access is read-only. The tool never writes to Macola or SAP.

## Macola connection: no setup
Built in: server `BITZERSQL`, database `010`, Windows authentication,
read-only (`ApplicationIntent=ReadOnly`, SELECT only). The ODBC driver is
picked automatically: the newest of ODBC Driver 18, 17, 13 for SQL Server,
then the "SQL Server" driver that ships with Windows. Run info shows the
settings source and the driver used; the form's banner shows the source.

Optional override (only if the server ever changes): a `config.local.ini`
next to `BOMCompare.exe`, or in the repository folder when running from
source. See `config.example.ini`; lines you leave out keep the built-in value.
The file is gitignored and never required.

## Layout
```
src/bom_compare/
  sap_loader.py      SAP RawData -> normalized lines
  macola_loader.py   Macola query DataFrame -> normalized lines (PLACEHOLDER column names)
  units.py           Unit map, EA=PC, KG never converted
  compare.py         Layer 1 comparison
  anomalies.py       anomaly checks
  categories.py      sorting tags (packaging, paint, oil ...)
  report.py          run + no-silent-drops check + Excel workbook
  pipeline.py        RunOptions / run(): one call for the command line and the form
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
