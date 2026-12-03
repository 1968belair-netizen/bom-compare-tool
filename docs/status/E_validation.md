# E. Validation harness: where I left off

_Updated 2026-12-03._

## Done
- `src/bom_compare/validation.py`: Macola SQL vs printed report (line-for-line alignment, explained vs load error per 9.6.6), SAP loader vs RawData (values plus phantom paths against the confirmed RawData rule, written independently of `sap_loader.py`), no-silent-drops check that reads the written workbook back, golden snapshot and cell diff.
- `python -m bom_compare.validate macola-load | sap-load | report`: writes a Summary + detail workbook, exit code 1 on FAIL.
- `tests/fixtures/known_cases.py` + `tests/test_known_cases.py`: 17 synthetic known cases (7 pass today, 10 wait on other work) (9.4.3, 9.6, jacob's "empty phantom on a physical part"). Cases waiting on other work are `xfail(strict=True)`.
- Golden report `tests/validation/golden_synthetic_report.json`, regenerate with `python tests/validation/regenerate_golden.py`.
- `docs/VALIDATION.md`: the 9.4 gate as a checklist for the laptop.
- Decisions E1–E6 in `docs/questions.md`.

## Waiting / next
- When PR #5 (SAP loader fix) merges: drop the "SAP rule" xfail markers (`empty_phantom_only`, `phantom_linking`, `test_current_sap_loader_passes_on_real_layout`). Checked locally: all three pass on the PR #5 loader.
- When A merges: drop the "A" markers that pass; regenerate the golden file if A changes the report.
- When B merges: check `screw_suggestion`, `same_contents_group`, `empty_phantom_physical_part` against B's real signatures and drop the markers.
- If C renames sheets, update `ALL_LINES_SHEET` / `LAYER1_SHEETS` / `INACTIVE_SHEET` in `validation.py`; C should call `check_workbook_lines` from `pipeline.run` (E6).
- Laptop: E1 header list for the printed report; then fill `docs/VALIDATION.md`.
