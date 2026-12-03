# Package C: Excel report and pipeline — where I left off

Branch `claude/project-thread-8w1t9q`. Synthetic data only.

## Done
- `pipeline.py`: `RunOptions` (contract fields + `model`, `validated_by`, `progress`), `run(opts) -> Path`,
  `run_full(opts)` (path + run), `search_models(prefix)`. Plain `PipelineError` messages (missing file,
  bad date, file open in Excel, live Macola not in this build).
- Optional wiring: `macola_sql.load_model/search_models` (A) and `matching.match_parts`,
  `groups.match_groups`, `overrides.read_previous` (B) are imported if present; tests stub them.
- `report.py`: Summary first (validation banner, counts by status/severity, other checks, top 20 findings,
  line checks, legend, sheet links); 'Side by side' tree (Macola left, SAP right, indented, aligned on matched
  parts, original numbers/qty/units both sides); new sheets Group map, Unmatched parts, Inactive in Macola,
  Cross-reference, Overrides (carried forward from `--previous`); anomalies get a Severity column (High first).
- Print setup on every sheet: landscape (Summary portrait), fit to width, title rows, header with model and
  "DRAFT – NOT VALIDATED", page numbers. Freeze panes and filters.
- No-drop check extended: All lines, Layer 1 (inactive Macola leaves allowed out), Side by side, Inactive sheet.
- CLI: `--as-of`, `--live-model`, `--search`, `--previous` (= `--crossref` = `--unit-map`), `--validated-by`,
  exit code 2 when a line is dropped.
- README, `docs/samples/sample_report_synthetic.xlsx`, questions C1–C5.

## Next (after A and B merge)
- Rebase on main; drop the line-table fallbacks that A makes unnecessary (`part_original`, dates, `inactive_reason`).
- Wire B for real: check `match_parts` / `match_groups` / `read_previous` signatures, use the Group map to put
  matched groups on the same row of 'Side by side', show B's high-severity "empty phantom on a physical part".
- Regenerate the sample report, re-run tests, then merge.
