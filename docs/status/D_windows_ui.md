# D. Windows form and packaging: where I left off

PR #4 (form, one-folder build) is merged. Branch `claude/project-thread-u7tkk7` now ships it the RMA Tools way.

## Done in the packaging PR
- Green/red Macola banner at the top of the form (`ui/startup.py`): one read-only `SELECT SUSER_SNAME()`;
  red shows a plain reason (not on the network/VPN, no read access to database 010, no SQL Server driver). Click to re-check.
- `bomcompare_log.txt` (rotating, 1 MB x 3) and `bomcompare_crash.txt` next to the exe (`ui/appfiles.py`);
  `local\` when run from source. Crash handlers for the main thread, worker threads and Tk callbacks.
- Folder layout: BOMCompare.exe, _internal\, README_BOMCompare.txt, SOP_BOMCompare.html, images\.
- `packaging/make_screenshots.py` takes the SOP pictures on every build (fake values, Pillow ImageGrab).
- `packaging/check_folder.py`: asInvoker manifest, no UPX sections, README/SOP/images, config present/absent.
- Actions artifact `BOMCompare-windows-test` (no config). `packaging/build_release.py` for the laptop:
  config check, build, copy config, folder check, `output\BOMCompare_<yyyymmdd>.zip`.
- `docs/INSTALL.md` rewritten to the RMA Tools steps.

## Form style (RMA Tools look)
`ui/style.py`: dark header band with the BITZER logo (`ui/assets/bitzer_logo.png`, bundled as data), Tahoma 10+,
bold sections and Compare button, strong green/red banner, exe/window icon from the logo (`build.make_icon`).
Open: exact RMA Tools style details (questions D6).

## Release (v0.9.0 onwards)
- Releases are built ONLY in GitHub Actions (`build.yml`). A `v*` tag on main publishes a GitHub Release
  with `BOMCompare_<version>.zip` (no config) marked Latest. `packaging/build_release.py` was removed.
- Exe has version info (CompanyName BITZER US, ProductName BOM Comparison Tool, FileVersion).
- Form matches the RMA Tools screenshots: header band (logo, TITLE // SUBTITLE, version), green line,
  light green status banner, STEP headings, dark green action button, dark grey table headers, status line
  with progress bar at the bottom. clam theme; Tahoma, Arial fallback; no ctypes in src/.
- Plan B (portable embeddable Python) is deferred. Work in progress saved at
  `/mnt/project-files/plan_b/portable_and_version_info.patch`.

## Next
1. jacob downloads v0.9.0 from Releases and double-clicks it. No thread runs the exe on the laptop.
