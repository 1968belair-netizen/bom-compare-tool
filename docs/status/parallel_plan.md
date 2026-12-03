# Parallel cloud plan, 2026-12-03

Compares what is on `main` (scaffold, PR #1) with plan phases 2–7 and section 9.6
(`docs/BOM_Tool_Plan_v2.md` on the discovery branch). Synthetic data only in the cloud.

## 1. Gaps

**Phase 2: Macola loader and model search**
- G1. `MACOLA_COLUMNS` are placeholders; the real names are known now (9.6, `docs/macola_discovery_summary.md`).
- G2. No live SQL: no pyodbc runner, no model search (`sql/macola_model_search.sql`), no `config.local.ini` reading, no read-only guard.
- G3. No as-of date; no start (`effectivity_dt`) / end (`obsolete_dt`) columns on the line table.
- G4. `MACOLA_QTY_IS_EXTENDED` switch still exists; 9.6.5 says always read qty per parent and compute extended.
- G5. Dash strip is a switch; 9.6.1 makes it the rule for matching only, with the original number shown on every sheet. Layer 1 has no original-number columns.
- G6. Phantom rule: M + N + components is coded but untested on real names; "GRP" vs rule disagreement is not flagged (9.6.2). `prod_cat 099`, purchased-with-BOM not used.
- G7. Inactive lines are compared today. 9.6.3: exclude by default (`active_path = 0`, incl. under inactive parent), list them on an "Inactive in Macola" sheet, and flag an SAP part that is inactive in Macola as a finding.
- G8. `active_same_component > 1` (overlapping effective dates) is not an anomaly yet (9.6.4).

**Phase 3: SAP loader**
- G9. RawData phantom-linking rule is a guess (the laptop thread checks it on the real file; it owns `sap_loader.py` for now).
- G10. CS12 / Fiori multilevel reader not built (plan says later). Deferred, not in today's split.

**Phase 4: Layer 1 Excel**
- G11. No Summary sheet; Side by side is a flat table, not "Macola left, SAP right, indented, aligned on matched parts".
- G12. Missing sheets: Inactive in Macola, Group map, Unmatched + suggestions, Cross-reference, Overrides. Management formatting (print setup, freeze panes, filters, legend) is basic.
- G13. CLI has no as-of date, live-model, or cross-reference options; no single pipeline function the UI can call.

**Phase 5: Layer 2**
- G14. Nothing built: group matching by contents (Match, Same contents different number, Combined in SAP, Split in SAP, Type differs, Content differs).
- G15. Part matching cascade not built: exact → user cross-reference sheet → untrusted migration mapping (conflicts become findings) → suggestions the user confirms.
- G16. User overrides sheet (phantom yes/no, cross-reference) is not read back.

**Phase 6: Windows UI and packaging**
- G17. No tkinter form, no PyInstaller folder build, no build in Actions.

**Phase 7: Validation (9.4)**
- G18. "No silent drops" check exists in `report.py`; nothing else: no golden files, no known-case tests (13 housings, empty phantoms, piston subassembly vs part, cylinder head GRP vs single line, M8×16 number difference, oil GA→L), no load-accuracy tool for SQL vs printed report (with 9.6.6 "explain, don't count" categories), no `docs/VALIDATION.md`.

## 2. Packages (one thread, one branch, one PR each)

Each package owns only the files listed. Anything unlisted (`units.py`, `categories.py`, `sap_loader.py`, `tests.yml`) is not touched today.
Each thread writes `docs/status/<letter>_<name>.md` and adds decisions under its own heading in `docs/questions.md`.
Where a package needs another package's code, it codes against the contract in section 3 and uses a stub in its own tests.

### A. Discovery integration (G1–G8)
Owns: `src/bom_compare/macola_loader.py`, `macola_sql.py` (new), `normalize.py`, `model.py`, `compare.py`, `anomalies.py`, `config.example.ini`, `requirements.txt`, `tests/conftest.py`, `tests/fixtures/synthetic_boms.py`, `tests/test_macola_loader.py`, `test_macola_sql.py`, `test_normalize.py`, `test_compare.py`, `test_anomalies.py`.
Starts after the discovery branch (`sql/`, plan 9.6) is on main.
Acceptance:
1. Real column names from 9.6; `MACOLA_COLUMNS_CONFIRMED = True`; `MACOLA_QTY_IS_EXTENDED` removed; extended always computed from qty per parent.
2. Line table gains `part_original`, `start_date`, `end_date`, `inactive_reason`, `phantom_signals` (rule / GRP / both / disagree), `active_same_component`, `seq_no`.
3. Dash strip and leading-zero strip used for matching only; Layer 1 table has Macola number and SAP number as given.
4. Layer 1 compares active lines only; SAP part inactive in Macola is a finding; inactive lines remain in the line table (nothing dropped).
5. Anomalies: GRP vs rule disagreement; `active_same_component > 1`.
6. `macola_sql.search_models(prefix)` and `macola_sql.load_model(model, as_of)` with read-only connection (SELECT only, `ApplicationIntent=ReadOnly`), tested with a fake connection; no server names in the repo.

### B. Layer 2: groups, part matching, cross-reference (G14–G16)
Owns: `src/bom_compare/groups.py`, `matching.py`, `overrides.py` (all new), `tests/test_groups.py`, `test_matching.py`, `test_overrides.py`, `tests/fixtures/layer2_boms.py`.
Acceptance:
1. `match_groups(macola_lines, sap_lines, part_matches)` returns the Group map frame (section 3) with all six statuses, each covered by a synthetic test.
2. `match_parts(...)` applies exact → cross-reference → migration mapping → suggestions, in that order; a migration-mapping claim that conflicts with contents is a finding, never applied silently.
3. Suggestions use same position in a matched group + same qty/unit + similar description, and are never auto-accepted.
4. Cross-reference and Overrides sheets read back from a previous report (round-trip test).
5. Every group from both sides appears in the Group map exactly once.

### C. Excel report and pipeline (G11–G13)
Owns: `src/bom_compare/report.py`, `__main__.py`, `pipeline.py` (new), `README.md`, `tests/test_report.py`, `test_pipeline.py`, `test_cli.py`, `tests/fixtures/make_fixture_files.py`, `docs/samples/` (synthetic sample report only).
Merges after A and B, then wires them in.
Acceptance:
1. Summary sheet first: counts by status and severity, top findings, validation-gate status (9.4) printed plainly ("Not validated: not for management").
2. Per-model sheet: Macola left, SAP right, indented by level, aligned on matched parts, colour legend, both original numbers and both original quantities/units.
3. New sheets: Inactive in Macola, Group map, Unmatched + suggestions, Cross-reference, Overrides (empty-but-valid until B data arrives).
4. Freeze panes, filters, column widths, landscape print, fits page width.
5. `pipeline.run(RunOptions) -> Path` used by the CLI; CLI gains `--as-of`, `--live-model`, `--crossref`.
6. No-drop check still runs on every run and stops the run on failure.

### D. Windows form and folder-style packaging (G17)
Owns: `src/bom_compare/ui/` (new), `packaging/` (new), `.github/workflows/build.yml` (new), `requirements-build.txt` (new), `tests/test_ui.py`, `docs/INSTALL.md`.
Acceptance:
1. tkinter form: model prefix search + pick list, as-of date (default today), SAP file picker, optional previous report (cross-reference/unit map), Compare, "Open output folder" via `os.startfile`.
2. Long work runs on a worker thread; errors shown in the form, not a crash.
3. No `subprocess` anywhere (a test greps `src/`).
4. PyInstaller one-folder (`--onedir`, no one-file) build on `windows-latest` in Actions, zip uploaded as an artifact; a smoke step runs the built exe with `--self-test` against the synthetic sample.
5. `docs/INSTALL.md`: plain numbered steps for jacob.

### E. Validation harness (G18)
Owns: `src/bom_compare/validation.py`, `validate.py` (new, `python -m bom_compare.validate`), `tests/validation/`, `tests/fixtures/known_cases.py`, `tests/test_known_cases.py`, `tests/test_validation.py`, `docs/VALIDATION.md`.
Acceptance:
1. Synthetic known cases from 9.4.3 plus 9.6 cases (overlapping dates, SAP part inactive in Macola, GRP/rule disagreement), each with the expected finding. Tests for unbuilt features use `xfail(strict=True)` naming the package; they turn green as A/B merge.
2. Golden report: a synthetic run's output compared cell-by-cell to a committed golden file, with a documented regenerate command.
3. Load-accuracy tool: SQL explosion vs printed-report export (extended vs extended), SAP loader vs RawData (row count, qty, phantom paths); differences classed as load error vs explained (description changed, date-driven) per 9.6.6.
4. Every input line accounted for exactly once, checked independently of `report.py`.
5. `docs/VALIDATION.md`: the 9.4 gate as a checklist jacob fills on the laptop.

## 3. Contracts between packages

- Line table (A): `model.LINE_COLUMNS` plus the new columns in A.2. Others read by name, never by position.
- `macola_sql.search_models(prefix: str) -> list[tuple[str, str]]` (number, description); `macola_sql.load_model(model: str, as_of: date | None) -> MacolaBom` (A).
- `groups.match_groups(...) -> pandas.DataFrame` with columns `Macola group, Macola number, SAP group, SAP number, Status, Severity, Macola type, SAP type, Detail` (B).
- `matching.match_parts(...) -> pandas.DataFrame` with columns `Macola part, SAP part, Method, Confidence, Status, Detail` (B); `overrides.read_previous(path) -> Overrides` (B).
- `pipeline.RunOptions(sap_file, macola_file=None, live_model=None, as_of=None, previous_report=None, order_qty=1, tolerance=0.02, out=...)`; `pipeline.run(opts) -> Path` (C). D's form builds a `RunOptions` and calls `run`.

## 4. Merge order
A and B and E build in parallel from main now; D builds against a stub pipeline. Merge A, then B, then E (drop its xfails as they pass), then C wires everything, then D. Each PR rebases on latest main before merge.
