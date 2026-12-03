# Open decisions

Each entry: question, options, **recommended option**, and the option the thread went with while waiting. jacob decides.

## A. Discovery integration

## B. Layer 2

## C. Excel report and pipeline

## D. Windows form and packaging

**D1. Where does the packaged app look for `config.local.ini`?**
Options: (a) next to `BOMCompare.exe`; (b) `%APPDATA%\BOMCompare\`; (c) the repository folder.
**Recommended: (a)**, one folder holds everything and an update only means keeping that one file.
Went with (a) in `docs/INSTALL.md`. Package A's `macola_sql` reads the config; when frozen
(`sys.frozen`) it should look in `Path(sys.executable).parent` first. Wired in when C/A merge.

**D2. Window only, or a console window too?**
Options: (a) windowed exe, errors shown in the form; (b) console exe that also shows a black window.
**Recommended: (a)**. Went with (a). `--self-test` writes `self_test.log` because there is no console.

**D3. What does `--self-test` run on?**
Options: (a) bundle the synthetic fixture module `tests/fixtures/synthetic_boms.py` (fake data only) into the app;
(b) keep a separate copy of fake data inside `src/bom_compare/ui/`.
**Recommended: (a)**, it stays in step when Package A changes the fixture to the real column names.
Went with (a).

**D4. How does jacob get the app?**
Options: (a) zip artifact on each Actions run (kept 30 days); (b) a GitHub Release per version.
**Recommended: (a) now, (b) once the validation gate (9.4) passes.** Went with (a).

**D5. Default output folder.**
Options: (a) `Documents\BOM Comparison Output`; (b) an `output` folder next to the exe.
**Recommended: (a)**, the app folder gets replaced on update. Went with (a); the form lets you change it.

## E. Validation harness

## Laptop thread
