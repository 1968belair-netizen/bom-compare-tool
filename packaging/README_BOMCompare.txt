BOMCompare - Macola vs SAP bill of materials check
==================================================

WHAT IT DOES
------------
BOMCompare compares a Macola bill of material with the BOM that SAP uses
for the same model, and writes the differences to an Excel report.
It is an independent check of the SAP set-up: it trusts nothing from the
migration by default.

SAFETY
------
- Read-only. BOMCompare never writes to Macola and never writes to SAP.
- It only reads Macola (with your own Windows login, read-only) and the
  SAP export file you choose.
- The only files it creates are the Excel report (in the output folder you
  choose), bomcompare_log.txt and bomcompare_crash.txt (in this folder).

WHAT IS IN THIS FOLDER
----------------------
  BOMCompare.exe          the program - double-click to start
  _internal\              files the program needs - do not move or delete
  README_BOMCompare.txt   this file
  SOP_BOMCompare.html     step-by-step instructions with pictures
  images\                 pictures used by the SOP
  bomcompare_log.txt      created when the program runs
  bomcompare_crash.txt    created only if the program hits an unexpected error

INSTALL
-------
No setup needed: the Macola connection is built in (your own Windows
login, read-only).
1. Download the zip from the link Jacob sends you.
2. Save it to your Documents folder. Right-click the zip > Properties >
   tick "Unblock" > OK. Then right-click the zip > Extract All... > Extract.
3. Open the extracted BOMCompare folder and double-click BOMCompare.exe.
   (If Windows shows "Windows protected your PC": click "More info", then
   "Run anyway". This is expected and approved by IT.)
4. Look at the bar at the top:
     GREEN  = ready to use.
     RED    = follow the message on the bar (see TROUBLESHOOTING).
              Click the red bar to check again.
You can still compare with a saved Macola file while the bar is red.
Optional: right-click BOMCompare.exe > Send to > Desktop (create shortcut).
Keep everything in the BOMCompare folder together.

USING IT
--------
1. Macola BOM: type the start of the model number, click Search, click the
   model in the list. (Or choose "Macola file" and pick a saved query result.)
2. As-of date: leave today's date, or type another date as YYYY-MM-DD.
3. SAP export: click Browse... and pick the production-order export (.xlsx).
4. Previous report (optional): pick an earlier report to reuse its
   cross-reference, overrides and unit map.
5. SAP order qty: leave blank to use the quantity in the SAP export.
6. Output folder: default is Documents\BOM Comparison Output.
7. Click Compare. When it says Done, click "Open output folder".
The report opens in Excel. Start with the Summary sheet.
Reports are "Not validated: not for management" until the validation
checklist (docs/VALIDATION.md) has been signed off.

TROUBLESHOOTING
---------------
- Red bar "Can't reach the Macola server": you are not on the BITZER
  network. Connect to the office network or VPN, then click the red bar.
- Red bar "Your Windows login has no read access to Macola database 010":
  ask IT to give your Windows login read access to Macola database 010.
- Red bar "No SQL Server driver found on this PC": ask IT to install
  "ODBC Driver 18 for SQL Server" from Microsoft.
- "Is it open in Excel?": close the report in Excel and click Compare again.
- Anything else: send the LAST LINES OF bomcompare_log.txt to Jacob
  (open it in Notepad, copy the last 30 lines). If bomcompare_crash.txt
  exists, send that file too.

UPDATING
--------
1. Close BOMCompare.
2. Delete the old BOMCompare folder (your reports are in a different folder
   and are not affected).
3. Install the new zip as above (steps 1 to 4).

QUICK CHECK (optional)
----------------------
Open a Command Prompt in this folder and run:
  BOMCompare.exe --self-test --out "%USERPROFILE%\Documents\BOM Comparison Output\selftest"
Then open self_test.log in that folder. The last line should be PASSED.
This uses made-up test data only.

CONTACT
-------
Jacob - send the last lines of bomcompare_log.txt with any question.

FOR JACOB / IT
--------------
Built-in settings: server BITZERSQL, database 010, Windows authentication,
read-only. The newest installed SQL Server ODBC driver is used
automatically. Only if the server ever changes: put a config.local.ini next
to BOMCompare.exe (example: config.example.ini in the repository). The bar
then says "Settings: config.local.ini". Never put a password in it.
