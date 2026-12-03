# D. Windows form and packaging: where I left off

Branch `claude/project-thread-u7tkk7`. Owns `src/bom_compare/ui/`, `packaging/`, `.github/workflows/build.yml`,
`requirements-build.txt`, `tests/test_ui.py`, `docs/INSTALL.md` (plus section D of `docs/questions.md`).

## Done
- Form (`ui/form.py`): live model search + pick list, or Macola file; as-of date (default today); SAP file;
  optional previous report; order qty; output folder; Compare; Open output folder (`os.startfile`).
- Logic without widgets (`ui/controller.py`): input checks with plain messages, worker thread + queue,
  friendly errors. Tested anywhere; widget test runs on Windows CI.
- `ui/backend.py`: imports `pipeline.RunOptions/run` (C) if present, else an interim pipeline on current main.
  Package A is on main: live search uses `macola_sql.search_models`, live load uses `macola_sql.load_model(model, as_of)`,
  file load passes `as_of` to `load_macola_frame`. Without `config.local.ini` the form shows A's plain error.
- `--self-test` (`ui/selftest.py`): synthetic run through the same worker path, writes `self_test.log`.
- `packaging/build.py`: PyInstaller in-process, `--onedir --windowed --noupx`, bundles `synthetic_boms`, `sql/` (when on main) and pyodbc for Package A.
- `.github/workflows/build.yml`: build on windows-latest, run exe `--self-test`, upload zip artifact.
- No-subprocess test (AST scan of `src/` and `packaging/`).

## Now
A, B, C are on main. The interim stub is gone: the form calls `pipeline.run(RunOptions)` with a progress
callback and `pipeline.search_models(prefix)`. Self-test expects Summary, Side by side, Run info.

## Next (laptop)
1. Download the `BOMCompare-windows` zip from the latest green build on main (docs/INSTALL.md, section A).
2. Put `config.local.ini` next to `BOMCompare.exe`, run `--self-test`, then search a real model prefix in the form.
3. If SentinelOne blocks the exe, send the alert to IT (no workaround).
