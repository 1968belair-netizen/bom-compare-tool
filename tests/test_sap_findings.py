"""'Findings for SAP team' sheet (jacob, 2026-12-04): one row per issue, answers carried forward.
Synthetic data only."""
import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import synthetic_boms as syn  # noqa: E402
from bom_compare import report as rp  # noqa: E402
from bom_compare import sap_findings as SF  # noqa: E402
from bom_compare import sheets  # noqa: E402
from bom_compare.pipeline import RunOptions, run_full  # noqa: E402

H = sheets.HEADER_ROW


@pytest.fixture
def files(tmp_path):
    sap_path = tmp_path / syn.SAP_FILE_NAME
    syn.write_sap_file(sap_path)
    mac_path = tmp_path / "macola.csv"
    syn.macola_query_result().to_csv(mac_path, index=False)
    return sap_path, mac_path


def _run(files, out, previous=None):
    return run_full(RunOptions(sap_file=files[0], macola_file=files[1], model=syn.MACOLA_MODEL, as_of=syn.AS_OF,
                               out=out, previous_report=previous))


@pytest.fixture
def first(files, tmp_path):
    return _run(files, tmp_path / "1.xlsx")


def _rows(path):
    ws = load_workbook(path)[SF.SHEET]
    head = [c.value for c in ws[H]]
    return head, [dict(zip(head, r)) for r in ws.iter_rows(min_row=H + 1, values_only=True)]


def test_sheet_right_after_summary_with_the_columns(first):
    wb = load_workbook(first.path)
    assert wb.sheetnames[:2] == ["Summary", SF.SHEET]
    head, _ = _rows(first.path)
    assert head == ["Issue no.", "Theme", "What's wrong", "Evidence", "Suggested check or fix", "Severity",
                    "Status", "Reason (Jacob)", "Notes", "Issue key"]
    assert wb[SF.SHEET]["A1"].value == SF.SHEET.upper()


def test_one_row_per_issue_not_per_part(first):
    f = first.run.sap_findings
    keys = list(f["Issue key"])
    assert len(keys) == len(set(keys))
    assert list(f["Issue no."]) == list(range(1, len(f) + 1))
    by_theme = f.groupby("Theme").size().to_dict()
    # kit 70000102 holds 3 parts and 70000110 holds 2: one row per kit
    assert by_theme[SF.KITS] == 2
    # packaging: a single row, however many lines
    assert by_theme[SF.PACKAGING] == 1
    pk = f[f["Theme"] == SF.PACKAGING].iloc[0]
    assert "70000190" in pk["Evidence"] and "70000192" in pk["Evidence"]
    for theme in (SF.OWN_EMPTY, SF.EMPTY_PHYSICAL, SF.OBSOLETE, SF.QUANTITY, SF.UNITS):
        assert by_theme.get(theme), theme
    # themes in the listed order
    order = [SF.THEMES.index(t) for t in f["Theme"]]
    assert order == sorted(order)
    # an empty SAP phantom is one issue, not also a 'part in SAP only'
    assert "ONLY-SAP:70800200" not in keys and "OWN-EMPTY:70800200" in keys


def test_evidence_has_both_quantities_units_and_sap_path(first):
    f = first.run.sap_findings.set_index("Issue key")
    q = f.loc["QTY:70000170"]
    assert q["Severity"] == "High"
    assert "Macola 700001-70: 2 EA" in q["Evidence"] and "SAP 000000000070000170: 3 PC" in q["Evidence"]
    assert "SAP order path: 70000170" in q["Evidence"]
    u = f.loc["UNIT:70000150"]
    assert "0.1 GA" in u["Evidence"] and "0.4 KG" in u["Evidence"]
    a = f.loc["OBS:70000185"]
    assert a["What's wrong"].startswith("Case A") and a["Severity"] == "High"
    assert f.loc["EMPTY-PHYS:70800600", "Severity"] == "High"
    assert "70000210" in f.loc["EMPTY-PHYS:70800600", "Evidence"]  # the Macola part it stands in for
    assert "70800500" in f.loc["OWN-EMPTY:70800200", "Evidence"]  # other-model housing holding its parts


def test_status_open_by_default_with_dropdown_and_colours(first):
    head, rows = _rows(first.path)
    assert {r["Status"] for r in rows} == {"Open"}
    ws = load_workbook(first.path)[SF.SHEET]
    dv = ws.data_validations.dataValidation
    assert any("Open" in str(d.formula1) and "Confirmed" in str(d.formula1) and "Not an issue" in str(d.formula1)
               for d in dv)
    sev = head.index("Severity") + 1
    for row in range(H + 1, ws.max_row + 1):
        value = ws.cell(row, sev).value
        assert value in ("High", "Review")  # colour always paired with the written severity
        assert ws.cell(row, 1).fill.fgColor.rgb[-6:] == rp.SEVERITY_FILL[value]


def test_answers_carry_forward_via_previous_report(files, first, tmp_path):
    wb = load_workbook(first.path)
    ws = wb[SF.SHEET]
    head = [c.value for c in ws[H]]
    col = {name: head.index(name) + 1 for name in head}
    for row in range(H + 1, ws.max_row + 1):
        key = ws.cell(row, col["Issue key"]).value
        if key == "QTY:70000170":
            ws.cell(row, col["Status"], "Confirmed")
            ws.cell(row, col["Reason (Jacob)"], "SAP has 3, drawing says 2")
            ws.cell(row, col["Notes"], "Sent to SAP team")
        if key == "PACKAGING":
            ws.cell(row, col["Status"], "Not an issue")
    # an answered issue that the next run no longer finds
    ws.append([99, SF.QUANTITY, "Old issue", "Macola 1 EA / SAP 2 PC", "Check", "High", "Confirmed",
               "Fixed in SAP", "", "QTY:99999999"])
    wb.save(first.path)

    second = _run(files, tmp_path / "2.xlsx", previous=first.path)
    f = second.run.sap_findings.set_index("Issue key")
    assert f.loc["QTY:70000170", "Status"] == "Confirmed"
    assert f.loc["QTY:70000170", "Reason (Jacob)"] == "SAP has 3, drawing says 2"
    assert f.loc["QTY:70000170", "Notes"] == "Sent to SAP team"
    assert f.loc["PACKAGING", "Status"] == "Not an issue"
    gone = f.loc["QTY:99999999"]
    assert gone["What's wrong"].startswith(SF.NO_LONGER_FOUND) and gone["Status"] == "Confirmed"
    assert gone["Reason (Jacob)"] == "Fixed in SAP"
    # untouched issues stay Open, and the same issues get the same keys
    assert set(first.run.sap_findings["Issue key"]) <= set(f.index)
    assert f.loc["OBS:70000185", "Status"] == "Open"

    # and once more: the answers survive a second carry-forward
    third = _run(files, tmp_path / "3.xlsx", previous=second.path)
    g = third.run.sap_findings.set_index("Issue key")
    assert g.loc["QTY:70000170", "Notes"] == "Sent to SAP team"
    assert g.loc["QTY:99999999", "What's wrong"].count(SF.NO_LONGER_FOUND) == 1


def test_unanswered_old_issue_is_not_kept(files, first, tmp_path):
    wb = load_workbook(first.path)
    wb[SF.SHEET].append([99, SF.QUANTITY, "Old issue", "", "", "High", "Open", "", "", "QTY:99999999"])
    wb.save(first.path)
    second = _run(files, tmp_path / "2.xlsx", previous=first.path)
    assert "QTY:99999999" not in set(second.run.sap_findings["Issue key"])


def test_parts_compared_reason_prefills_obsolete_issue(files, first, tmp_path):
    from bom_compare import findings as F
    wb = load_workbook(first.path)
    ws = wb[rp.PARTS]
    head = [c.value for c in ws[H]]
    part_col, reason_col = head.index(sheets.label(rp.PARTS, "Part")) + 1, head.index(F.REASON) + 1
    for row in range(H + 1, ws.max_row + 1):
        if str(ws.cell(row, part_col).value) == "70000195":
            ws.cell(row, reason_col, "Simple supersession")
    wb.save(first.path)
    second = _run(files, tmp_path / "2.xlsx", previous=first.path)
    f = second.run.sap_findings.set_index("Issue key")
    assert f.loc["OBS:70000195", "Reason (Jacob)"] == "Simple supersession"
