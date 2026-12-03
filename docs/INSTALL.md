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
  config.local.ini        (you copy it in; never in the zip)
  bomcompare_log.txt      (created when it runs)
  bomcompare_crash.txt    (only after an unexpected error)
```

## A. Install for users

1. Save the `BOMCompare_v<version>_<commit>.zip` from the BOMCompare-windows artifact to your **Documents** folder.
2. Right-click the zip > **Properties**. If there is an **Unblock** box at the bottom, tick it and click **OK**.
3. Right-click the zip > **Extract All...** > **Extract**.
4. Open the extracted **BOMCompare** folder and double-click **BOMCompare.exe**.
5. If Windows shows **Windows protected your PC**: click **More info**, then **Run anyway** (accepted by IT).
6. Check the bar at the top: **green** = connected to Macola as your Windows user; **red** = not connected, with the reason.
7. Step-by-step use with pictures: open `SOP_BOMCompare.html` in the same folder.
8. Problems: send the last 30 lines of `bomcompare_log.txt` (and `bomcompare_crash.txt` if it exists) to Jacob.

Updating: close BOMCompare, delete the old BOMCompare folder, repeat steps 1 to 5. Reports are kept
(they are in `Documents\BOM Comparison Output`).

## B. Where releases come from

Releases are built **only in GitHub Actions**, never on the laptop (SentinelOne quarantined a locally built exe).
No thread launches, self-tests or builds an .exe on the laptop; only Jacob double-clicks the app.

1. Open the release run named in the release note (e.g. tag `v0.9.0`), or
   <https://github.com/1968belair-netizen/bom-compare-tool/actions/workflows/build.yml> and the newest green run on `main`.
2. Scroll to **Artifacts** and download **BOMCompare-windows**. It contains `BOMCompare_v<version>_<commit>.zip`.
3. The zip has **no config**. After extracting, copy your `config.local.ini` next to `BOMCompare.exe`.
4. Install it with section A.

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
