# A. Discovery integration: where I left off

_2026-12-03, cloud thread. Synthetic data only._

## Done
- `macola_loader.py` reads the real `sql/macola_bom_explosion.sql` aliases (`MACOLA_COLUMNS_CONFIRMED = True`). `MACOLA_QTY_IS_EXTENDED` and the dash switch are gone: extended qty is always qty per parent multiplied through the parents; the query's `qty_extended` is only a cross-check.
- Line table (`model.LINE_COLUMNS`) gained `part_original`, `start_date`, `end_date`, `inactive_reason`, `phantom_signals`, `active_same_component`, `seq_no`. `finalize()` fills safe defaults for the SAP loader, so `sap_loader.py` was not touched.
- `normalize.match_key()` is the one matching rule (dashes out; leading zeros out when all digits). `part` = match key, `part_original` = as the system shows it.
- As-of date: `load_macola_frame(..., as_of=)` / `macola_sql.load_model(model, as_of)`. The tool judges activity itself (obsolete flag, start/end date, inactive parent) and warns if the query's `active_path` disagrees.
- Layer 1 (`compare.py`) compares active lines only. New columns `Macola number`, `SAP number`, `Macola inactive lines`. New status `Inactive in Macola` (High): SAP has the part, Macola only has inactive lines. `compare.layer1_leaf_ids()` tells the no-drop check which lines Layer 1 must list.
- Anomalies: `Phantom signals disagree`; `Same component active twice (overlapping dates)`; inactive-line entries now carry the reason.
- `macola_sql.py`: `search_models(prefix)`, `load_model(model, as_of)`, read-only guard, `ApplicationIntent=ReadOnly` + `readonly=True`, rollback and close after each call, config from `config.local.ini`. Tested with a fake connection. `pyodbc` added to requirements (imported lazily).

## Touched outside my list (minimal, for C to keep)
- `report.py`: the no-drop check uses `compare.layer1_leaf_ids()` (active leaves) instead of all leaves.
- `tests/test_report.py`: the placeholder-warning test became "no Macola warnings on a clean query".

## After PR #7 merged
- A3 answered (laptop): compare on the BOM line unit (`mfg_uom`); new line-table column `item_unit`; anomaly "Line unit differs from item unit".
- SAP fixture alignment to the 37 real headers + real linking rule + RawHeader sheet is done locally, waiting for the laptop's SAP loader PR #5 to merge, then it goes on this branch.

## Next
- When the laptop's SAP loader fix merges: align `tests/fixtures/synthetic_boms.py` SAP rows to the 37 real headers (`tests/fixtures/sap_rawdata_headers.txt`) and the real phantom-linking rule.
- Laptop: try `python -c "from bom_compare.macola_sql import search_models; print(search_models('4HTE'))"` (no config file needed: built-in BITZERSQL / 010); then `load_model('4HTE-15-2NU-0K')` and compare with the printed report.
- Decisions A1–A8 approved 2026-12-03: docs/decisions.md.
