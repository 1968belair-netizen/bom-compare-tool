# Installing the BOM Comparison Tool on Windows

The tool is a folder with `BOMCompare.exe` in it. Nothing is installed into Windows,
there is no installer, and it never writes to Macola or SAP.

## A. Get the app (packaged, recommended)

1. Open <https://github.com/1968belair-netizen/bom-compare-tool/actions/workflows/build.yml> and sign in to GitHub.
2. Click the newest run with a green check on the `main` branch.
3. Scroll to **Artifacts** and click **BOMCompare-windows**. A zip downloads.
4. Open your Downloads folder, right-click the zip, choose **Properties**. If you see an **Unblock** box at the bottom, tick it and click **OK**.
5. Right-click the zip, choose **Extract All...**, and extract it to
   `C:\Users\jpopphan\Documents\BOM Comparison Tool\app`.
   You now have `...\app\BOMCompare\BOMCompare.exe` and a folder `_internal` next to it. Keep them together.
6. For live Macola (once that part is merged): copy your `config.local.ini` into the same folder as `BOMCompare.exe`.
   Never put `config.local.ini` in the repository.
7. Double-click `BOMCompare.exe`. Optional: right-click it, **Send to > Desktop (create shortcut)**.

If SentinelOne or Windows SmartScreen stops it, do not try to get around it. Send the alert text to IT
and ask them to allow the folder `...\app\BOMCompare\`. The app is built as a plain folder (no one-file
unpacking into %TEMP%, no UPX compression, no subprocess calls) to keep this unlikely.

### Check a fresh install

1. Open the **Start** menu, type `cmd`, press **Enter**.
2. Run (one line):

   ```
   "%USERPROFILE%\Documents\BOM Comparison Tool\app\BOMCompare\BOMCompare.exe" --self-test --out "%USERPROFILE%\Documents\BOM Comparison Output\selftest"
   ```
3. Open `Documents\BOM Comparison Output\selftest\self_test.log`. The last line should be `PASSED`.
   This uses fake (synthetic) data only.

## B. Use the form

1. **Macola BOM**: either
   - **Live Macola**: type the start of the model number (for example `4HTE`), click **Search**, click the model in the list; or
   - **Macola file**: click **Browse...** and pick a saved Macola query result (`.csv` or `.xlsx`).
2. **As-of date**: leave today's date, or type another date as `YYYY-MM-DD`.
3. **SAP export**: click **Browse...** and pick the production-order export (`.xlsx` with the `RawData` sheet).
4. **Previous report** (optional): pick an earlier report to reuse its cross-reference, overrides and unit map.
5. **SAP order qty**: leave it blank to use the quantity in the SAP export (or 1). Type a number only to override it.
6. **Output folder**: defaults to `Documents\BOM Comparison Output`.
7. Click **Compare**. The window stays usable while it works. When it says **Done**, click **Open output folder**.
8. If something is wrong, the message under the buttons says what, and the box below shows details to send to Claude.

## C. Update to a newer build

1. Close the app.
2. Delete the old `...\app\BOMCompare` folder (keep `config.local.ini` somewhere first).
3. Repeat section A steps 1 to 6.

## D. Run from source (for Claude Code on the laptop)

1. Install Python 3.12 from <https://www.python.org/downloads/windows/> (tick **Add python.exe to PATH**).
2. In a terminal, in the repository folder:

   ```
   python -m venv .venv
   .venv\Scripts\activate
   python -m pip install -r requirements-dev.txt
   set PYTHONPATH=src
   python -m bom_compare.ui
   ```
3. To build the app folder yourself: `python -m pip install -r requirements-build.txt` then `python packaging\build.py`.
   The result is `dist\BOMCompare\`.
