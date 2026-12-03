# E. Validation harness: where I left off

_Updated 2026-12-03._

## Done
- `src/bom_compare/validation.py`: Macola SQL vs printed report (line-for-line alignment, explained vs load error per 9.6.6), SAP loader vs RawData (values plus phantom paths against the confirmed RawData rule, written independently of `sap_loader.py`), no-silent-drops check that reads the written workbook back, golden snapshot and cell diff.
- `python -m bom_compare.validate macola-load | sap-load | report`: writes a Summary + detail workbook, exit code 1 on FAIL.
- `tests/fixtures/known_cases.py` + `tests/test_known_cases.py`: 17 synthetic known cases (9.4.3, 9.6, jacob's "empty phantom on a physical part"). Cases waiting on other work are `xfail(strict=True)`.
- Golden report `tests/validation/golden_synthetic_report.json`, regenerate with `python tests/validation/regenerate_golden.py`.
- `docs/VALIDATION.md`: the 9.4 gate as a checklist for the laptop.
- Decisions E1–E6 in `docs/questions.md`.

## Updated after A (#7) and the SAP loader fix (#5) merged
- Known-case Macola frames now use the real SQL aliases. All A and SAP-rule cases pass; their xfail markers are gone. All 17 cases pass after B (#6) merged: the physical-part and screw-suggestion cases call B's `group_anomalies` and `run_layer2` directly until C puts Layer 2 into the report.
- No-drop check follows 9.6.3: active part lines compared once; inactive lines marked, not compared, and on 'Inactive in Macola' once if that sheet exists.
- Printed report read by position (laptop layout), B/L item cross-check. Golden file regenerated.

## Updated after C (#8) merged
- Workbook check reads 'Parts compared' (Layer 1) and 'Number as given'; the new 'Side by side' tree is skipped.
- E6 (approved): `pipeline.run` re-reads every workbook with `check_workbook_lines` and stops with "Line check failed" if a line is missing.
- Golden file now built through `pipeline.run` (Layer 1 + Layer 2, as-of 2026-12-03); Summary run time masked.

## Waiting / next
- Point `empty_phantom_physical_part` at the report's Anomalies table (C wires B's anomalies in) instead of calling `group_anomalies` directly.
- Laptop: run `validate macola-load` on 4HTE-15-2NU-0K against its printed report, then fill `docs/VALIDATION.md`.
- Note for whoever owns pipeline: `RunOptions.order_qty` defaults to 1.0, so the RawHeader order quantity (#5) is never used by the pipeline.
