import pandas as pd
import pytest
from openpyxl import load_workbook

import synthetic_boms as syn
from bom_compare.__main__ import main
from bom_compare.report import NoSilentDropsError, check_no_drops, write_workbook
from bom_compare.units import UnitMap

SHEETS = ["Side by side", "Discrepancies", "Anomalies", "All lines", "Unit map", "Run info"]


def test_no_silent_drops(run, macola, sap):
    assert len(run.all_lines) == len(macola.lines) + len(sap.lines)
    checks = dict(run.run_info)
    assert checks["Line check Macola"].startswith("OK")
    assert checks["Line check SAP"].startswith("OK")


def test_drop_is_detected(run, macola, sap):
    broken = run.all_lines.iloc[1:]
    with pytest.raises(NoSilentDropsError):
        check_no_drops(macola, sap, broken, run.side_by_side)
    side = run.side_by_side.iloc[1:]
    with pytest.raises(NoSilentDropsError):
        check_no_drops(macola, sap, run.all_lines, side)


def test_no_macola_warnings_on_clean_synthetic_query(run):
    assert not any(k == "WARNING" and "Macola" in v for k, v in run.run_info)


def test_workbook_layout(run, tmp_path):
    path = write_workbook(run, tmp_path / "out" / "report.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames == SHEETS
    ws = wb["Side by side"]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref.startswith("A1:")
    assert ws.max_row == len(run.side_by_side) + 1
    header = [c.value for c in ws[1]]
    status_col = header.index("Status")
    fills = {row[status_col].value: row[0].fill.fgColor.rgb for row in ws.iter_rows(min_row=2)}
    assert fills["Match"].endswith("C6EFCE")
    assert fills["Missing in SAP"].endswith("FFC7CE")
    part_col = header.index("Part")
    assert all(isinstance(r[part_col].value, str) for r in ws.iter_rows(min_row=2))


def test_unit_map_sheet_read_back(run, tmp_path):
    path = write_workbook(run, tmp_path / "r.xlsx")
    um = UnitMap.from_frame(pd.read_excel(path, sheet_name="Unit map", dtype=str))
    assert um.rows == UnitMap().rows


def test_cli_end_to_end(tmp_path, capsys):
    sap_path = tmp_path / syn.SAP_FILE_NAME
    syn.sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
    mac_path = tmp_path / "macola.csv"
    syn.macola_query_result().to_csv(mac_path, index=False)
    out = tmp_path / "report.xlsx"
    assert main(["--sap", str(sap_path), "--macola", str(mac_path), "--model", syn.MACOLA_MODEL,
                 "--out", str(out)]) == 0
    assert out.exists()
    assert "Line check SAP: OK" in capsys.readouterr().out
    # second run reads the edited Unit map back
    assert main(["--sap", str(sap_path), "--macola", str(mac_path), "--unit-map", str(out),
                 "--out", str(tmp_path / "r2.xlsx")]) == 0
