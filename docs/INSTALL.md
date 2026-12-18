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
  bomcompare_log.txt      (created when it runs)
  bomcompare_crash.txt    (only after an unexpected error)
```

## A. Install for users

1. Save `BOMCompare_<version>.zip` from the Releases page (section B) to your **Documents** folder.
2. Right-click the zip > **Properties**. If there is an **Unblock** box at the bottom, tick it and click **OK**.
3. Right-click the zip > **Extract All...** > **Extract**.
4. Open the extracted **BOMCompare** folder and double-click **BOMCompare.exe**.
5. If Windows shows **Windows protected your PC**: click **More info**, then **Run anyway** (accepted by IT).
6. Check the bar at the top: **green** = ready (connected to Macola as your Windows user); **red** = follow
   the message on it (not on the BITZER network/VPN, no read access to database 010, or no SQL Server driver).
7. Step-by-step use with pictures: open `SOP_BOMCompare.html` in the same folder.
8. Problems: send the last 30 lines of `bomcompare_log.txt` (and `bomcompare_crash.txt` if it exists) to Jacob.

Updating: close BOMCompare, delete the old BOMCompare folder, repeat steps 1 to 5. Reports are kept
(they are in `Documents\BOM Comparison Output`).

## B. Where releases come from

Download from the repository's **Releases** page, the one marked **Latest**:
<https://github.com/1968belair-netizen/bom-compare-tool/releases/latest>
The attached file is `BOMCompare_<version>.zip` (for example `BOMCompare_0.9.17.zip`). Nothing else is
needed: the Macola connection (server BITZERSQL, database 010, your Windows login, read-only) is built in and
the ODBC driver is picked automatically. Follow section A.

How releases are made: only GitHub Actions builds them, never the laptop (SentinelOne quarantined a locally
built exe). No thread launches, self-tests or builds an .exe on the laptop; only Jacob double-clicks the app.
A release is a version: when `bom_compare.__version__` changes and the build on `main` is green, Actions
publishes GitHub Release `v<version>` with the zip attached. Builds with an unchanged version only upload the
`BOMCompare-windows` artifact (for testing) and do not touch the Releases page.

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
No `config.local.ini` is needed from source either; the built-in Macola settings are used.

## F. For Jacob / IT: optional override

Only if the Macola server or database ever changes: put a `config.local.ini` next to `BOMCompare.exe` (or in
the repository folder when running from source), using `config.example.ini` as the example. Only the lines you
set are overridden. The banner and Run info then say "Settings: config.local.ini". Never put a password in it.
