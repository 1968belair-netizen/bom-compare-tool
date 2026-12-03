# Installing BOMCompare on Windows

BOMCompare ships the same way as RMA Tools: a PyInstaller one-folder app (Python 3.12, tkinter + pyodbc,
no UPX, manifest asInvoker, no installer), distributed as a zip. It never writes to Macola or SAP.

The folder looks like this:

```
BOMCompare\
  BOMCompare.exe
  _internal\
  README_BOMCompare.txt
  SOP_BOMCompare.html
  images\
  config.local.ini        (release zip only)
  bomcompare_log.txt      (created when it runs)
  bomcompare_crash.txt    (only after an unexpected error)
```

## A. Install for users (release zip)

1. Save `BOMCompare_<yyyymmdd>.zip` to your **Documents** folder.
2. Right-click the zip > **Properties**. If there is an **Unblock** box at the bottom, tick it and click **OK**.
3. Right-click the zip > **Extract All...** > **Extract**.
4. Open the extracted **BOMCompare** folder and double-click **BOMCompare.exe**.
5. If Windows shows **Windows protected your PC**: click **More info**, then **Run anyway** (accepted by IT).
6. Check the bar at the top: **green** = connected to Macola as your Windows user; **red** = not connected, with the reason.
7. Step-by-step use with pictures: open `SOP_BOMCompare.html` in the same folder.
8. Problems: send the last 30 lines of `bomcompare_log.txt` (and `bomcompare_crash.txt` if it exists) to Jacob.

Updating: close BOMCompare, delete the old BOMCompare folder, repeat steps 1 to 5. Reports are kept
(they are in `Documents\BOM Comparison Output`).

## B. Make the release zip (Jacob's laptop, Claude Code)

Run in the repository folder. Needs `config.local.ini` filled in, in the repository folder.

```
git pull
python -m pip install -r requirements-build.txt
python packaging\build_release.py
```

1. It takes the SOP screenshots (fake data; a window flashes for a few seconds), builds `dist\BOMCompare\`,
   copies `config.local.ini` into it, checks the folder, and writes `output\BOMCompare_<yyyymmdd>.zip`.
2. `output\` and `dist\` are gitignored. Never commit or upload the zip: it contains `config.local.ini`.
3. Install it yourself with section A, then run the quick check in section D.

## C. Test build from GitHub Actions (no config, for checking only)

1. Open <https://github.com/1968belair-netizen/bom-compare-tool/actions/workflows/build.yml>.
2. Click the newest green run on `main`, scroll to **Artifacts**, download **BOMCompare-windows-test**.
3. The zip inside is `BOMCompare_test_<commit>.zip`. Install it with section A.
   The bar is red (`config.local.ini not found`) because the test build has no config; a saved Macola file still works.

## D. Quick check of any install

Open a Command Prompt in the BOMCompare folder and run:

```
BOMCompare.exe --self-test --out "%USERPROFILE%\Documents\BOM Comparison Output\selftest"
```

Open `self_test.log` in that folder. The last line should be `PASSED`. Made-up test data only.

## E. Run from source (Claude Code on the laptop)

```
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements-dev.txt
set PYTHONPATH=src
python -m bom_compare.ui
```

From source, `bomcompare_log.txt` and `bomcompare_crash.txt` go to `local\` (gitignored).
