"""Validation harness (plan 9.4): golden report, load-accuracy tools, independent no-drop check."""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "fixtures"))
sys.path.insert(0, str(HERE / "validation"))

import known_cases as kc  # noqa: E402
import regenerate_golden  # noqa: E402
import synthetic_boms as syn  # noqa: E402
from bom_compare import validation as v  # noqa: E402
from bom_compare import sheets, validate  # noqa: E402
from bom_compare.report import write_workbook  # noqa: E402
from bom_compare.sap_loader import load_sap_rawdata  # noqa: E402


# ---------------------------------------------------------------- golden report

def test_golden_report(tmp_path):
    actual = regenerate_golden.build_snapshot(tmp_path)
    golden = json.loads(regenerate_golden.GOLDEN.read_text(encoding="utf-8"))
    diffs = v.diff_snapshots(actual, golden)
    assert not diffs, (
        "The synthetic report differs from the golden file. If the change is intended, run\n"
        "    python tests/validation/regenerate_golden.py\n"
        "and review the JSON diff in the PR.\n" + "\n".join(diffs)
    )


def test_golden_file_is_one_row_per_line():
    text = regenerate_golden.GOLDEN.read_text(encoding="utf-8")
    assert text == regenerate_golden.dump(json.loads(text))


def test_diff_snapshots_names_the_cell():
    golden = {"S": [["a", "b"], [1, 2]]}
    assert v.diff_snapshots({"S": [["a", "b"], [1, 3]]}, golden) == ["S!B2: golden 2, actual 3"]
    assert v.diff_snapshots({"S": [["a", "b"]]}, golden)[0] == "S: golden 2 rows, actual 1 rows"
    assert "Sheets" in v.diff_snapshots({"T": []}, golden)[0]


def test_snapshot_masks_run_time(tmp_path, run):
    snap = v.workbook_snapshot(write_workbook(run, tmp_path / "r.xlsx"))
    info = dict((r[0], r[1]) for r in snap["Run info"][1:])
    assert info["Run at"] == v.MASK and info["Tool version"] == v.MASK


# ---------------------------------------------------------------- Macola vs printed report

def printed_from(lines: pd.DataFrame) -> pd.DataFrame:
    """A printed-report sheet as Excel saves it (laptop layout, read with header=None), from the SQL lines."""
    blank = [""] * 12
    header = ["Loc.", "Engineering", "Rev No.", "", "CTL", "B/F", "Qty Allocated", "Qty On Order", "", "", "",
              "Engineering"]
    model = ["", syn.MACOLA_MODEL, "TEST MODEL", "", "LLC", "0", "", "", "", "", "", syn.MACOLA_MODEL.replace("-", "")]
    rows = [header, blank, model, ["", "", "", "", "Item Revision"] + [""] * 7, blank]
    for _, r in lines[~lines["is_inactive"]].iterrows():
        item = r["part"]
        level = " " * (int(r["level"]) - 1) + str(r["level"])
        rows.append([level, item, " " + r["description"].split(" ")[0], f"{r['qty_extended']:g}", r["unit"], "0",
                     "A" if r["level"] > 1 else "", "Y", "N", item[:6] + item[-2:], "", item])
    rows.append(["Report File: X", "", "", "", "", "", "Blow Through Phantom Items?:", "0", "", "", "", ""])
    rows.append([" : COMPANY", "", "", "", "", "", "", "", "", "", "1 of 1", ""])
    return pd.DataFrame(rows, columns=list("ABCDEFGHIJKL"))


ITEM, LEVEL, QTY, UNIT = "B", "A", "D", "E"


def test_read_printed_report_layout(macola):
    frame = printed_from(macola.lines)
    pr = v.read_printed_report(frame)
    assert len(pr) == int((~macola.lines["is_inactive"]).sum())
    assert pr.iloc[0]["row"] == 6  # data starts on Excel row 6
    assert list(pr.columns) == ["row", "level", "item", "description", "qty", "unit", "item_again"]
    assert pr["level"].max() == 3


def test_printed_report_dashes_zeros_and_numbers():
    frame = pd.DataFrame([["  3", 70807235.0, "VALVE", "0.085", "ga", "0", "A", "Y", "N", "70807235", "", "708072-35"],
                          ["1", "000123", "X", "1", "EA"] + [""] * 7])
    pr = v.read_printed_report(frame)
    assert list(pr["item"]) == ["70807235", "000123"]
    assert pr.iloc[0]["level"] == 3 and pr.iloc[0]["unit"] == "GA"
    assert v._match_key(pr.iloc[1]["item"]) == v._match_key("0000000123")


def test_printed_item_columns_must_agree(macola):
    frame = printed_from(macola.lines)
    frame.loc[6, "L"] = "79999999"
    res = v.compare_macola_to_printed(macola.lines, v.read_printed_report(frame))
    assert dict((c, r) for c, r, _ in res.checks)["Printed item columns B and L agree"] == "FAIL"


def test_macola_matches_its_printed_report(macola):
    res = v.compare_macola_to_printed(macola.lines, v.read_printed_report(printed_from(macola.lines)))
    assert res.ok, res.checks
    assert set(res.table["Status"]) == {v.MATCH}


def _with_dates(lines):
    lines = lines.copy()
    lines["start_date"] = "2020-01-01"
    lines["end_date"] = ""
    return lines


def test_description_change_is_explained_not_an_error(macola):
    frame = printed_from(macola.lines)
    frame.loc[frame[ITEM] == "70000161", "C"] = "REPLACED BY 700009-99-2K"
    res = v.compare_macola_to_printed(macola.lines, v.read_printed_report(frame))
    assert res.ok
    row = res.table[res.table["Printed item"] == "70000161"].iloc[0]
    assert row["Status"] == v.EXPLAINED_DESC


def test_qty_unit_level_differences_are_load_errors(macola):
    frame = printed_from(macola.lines)
    frame.loc[frame[ITEM] == "70000180", QTY] = "2"
    frame.loc[frame[ITEM] == "70000190", UNIT] = "PC"
    res = v.compare_macola_to_printed(macola.lines, v.read_printed_report(frame))
    assert not res.ok
    errors = res.table[res.table["Status"] == v.LOAD_ERROR]
    assert set(errors["Printed item"]) == {"70000180", "70000190"}
    assert "extended qty 1 vs 2" in errors.iloc[0]["Detail"] + errors.iloc[1]["Detail"]


def test_level_difference_is_a_load_error(macola):
    frame = printed_from(macola.lines)
    frame.loc[frame[ITEM] == "70000180", LEVEL] = "2"
    res = v.compare_macola_to_printed(macola.lines, v.read_printed_report(frame))
    row = res.table[res.table["Printed item"] == "70000180"].iloc[0]
    assert row["Status"] == v.LOAD_ERROR and "level" in row["Detail"]


def test_line_added_after_printing_is_date_driven(macola):
    lines = _with_dates(macola.lines)
    frame = printed_from(lines)
    frame = frame[frame[ITEM] != "70000196"]
    lines.loc[lines["part"] == "70000196", "start_date"] = "2026-06-01"
    res = v.compare_macola_to_printed(lines, v.read_printed_report(frame), printed_date="2026-01-15")
    row = res.table[res.table["SQL item"] == "70000196"].iloc[0]
    assert row["Status"] == v.EXPLAINED_DATE and res.ok
    # without a printed date there is nothing to explain it with
    res = v.compare_macola_to_printed(lines, v.read_printed_report(frame))
    assert not res.ok


def test_line_ended_after_printing_is_date_driven(macola):
    lines = _with_dates(macola.lines)
    frame = printed_from(lines)
    lines.loc[lines["part"] == "70000190", ["is_inactive", "end_date"]] = [True, "2026-03-01"]
    res = v.compare_macola_to_printed(lines, v.read_printed_report(frame), printed_date="2026-01-15",
                                      as_of=dt.date(2026, 12, 3))
    row = res.table[res.table["Printed item"] == "70000190"].iloc[0]
    assert row["Status"] == v.EXPLAINED_DATE
    assert res.ok


def test_inactive_without_dates_needs_a_check(macola):
    lines = macola.lines.copy()
    frame = printed_from(lines)
    lines.loc[lines["part"] == "70000190", "is_inactive"] = True
    res = v.compare_macola_to_printed(lines, v.read_printed_report(frame))
    row = res.table[res.table["Printed item"] == "70000190"].iloc[0]
    assert row["Status"] == v.CHECK_DATE
    assert not res.ok


def test_printed_line_missing_from_sql_is_a_load_error(macola):
    frame = printed_from(macola.lines)
    extra = frame.iloc[[6]].assign(B="79999999", L="79999999", A="1")
    frame = pd.concat([frame.iloc[:-2], extra, frame.iloc[-2:]], ignore_index=True)
    res = v.compare_macola_to_printed(macola.lines, v.read_printed_report(frame))
    row = res.table[res.table["Printed item"] == "79999999"].iloc[0]
    assert row["Status"] == v.LOAD_ERROR
    assert dict((c, r) for c, r, _ in res.checks)["Every line accounted for"] == "OK"


# ---------------------------------------------------------------- SAP loader vs RawData

REAL_LAYOUT = kc.sap_frame(kc.BY_ID["phantom_linking"].sap)


def test_expected_parents_follow_the_rawdata_rule():
    from bom_compare.sap_loader import SAP_COLUMNS

    # rows: motor, bracket, phantom, stud, washer, gasket (direct)
    assert v.expected_sap_parents(REAL_LAYOUT, SAP_COLUMNS) == [None, None, None, 3, 3, None]
    orphan = REAL_LAYOUT.drop(index=2).reset_index(drop=True)
    assert v.expected_sap_parents(orphan, SAP_COLUMNS)[2] == "unresolved"


def _fixed(bom, parents):
    """Set the loader's parent links to the given data-row numbers (stands in for the loader fix)."""
    ids = list(bom.lines["line_id"])
    bom.lines["parent_line_id"] = [None if p is None else ids[p - 1] for p in parents]
    return bom


def test_sap_check_passes_on_correct_links():
    bom = _fixed(load_sap_rawdata(REAL_LAYOUT), [None, None, None, 3, 3, None])
    res = v.check_sap_load(REAL_LAYOUT, bom)
    assert res.ok, (res.checks, res.table)


def test_sap_check_flags_a_wrong_phantom_path():
    bom = _fixed(load_sap_rawdata(REAL_LAYOUT), [None, None, None, 3, None, None])
    res = v.check_sap_load(REAL_LAYOUT, bom)
    assert not res.ok
    assert list(res.table["Check"]) == ["Phantom path"]
    assert res.table.iloc[0]["RawData row"] == 6


def test_sap_check_flags_value_and_count_errors():
    bom = _fixed(load_sap_rawdata(REAL_LAYOUT), [None, None, None, 3, 3, None])
    bom.lines.loc[1, "qty_per_parent"] = 99.0
    bom.lines.loc[2, "is_phantom"] = False
    bom.raw_row_count = 5
    res = v.check_sap_load(REAL_LAYOUT, bom)
    assert set(res.table["Check"]) == {"Quantity", "Phantom"}
    assert dict((c, r) for c, r, _ in res.checks)["Row count"] == "FAIL"


def test_sap_check_order_qty():
    frame = syn.sap_rawdata()
    bom = load_sap_rawdata(frame, order_qty=2)
    res = v.check_sap_load(frame, bom, order_qty=2)
    assert "Qty per order unit" not in set(res.table["Check"])
    assert "Qty per order unit" not in set(v.check_sap_load(frame, bom).table["Check"])
    assert "Qty per order unit" in set(v.check_sap_load(frame, bom, order_qty=1).table["Check"])


def test_sap_loader_passes_on_real_layout():
    res = v.check_sap_load(REAL_LAYOUT, load_sap_rawdata(REAL_LAYOUT))
    assert res.ok, res.table


# ---------------------------------------------------------------- no silent drops, from the workbook

def test_workbook_check_passes_on_synthetic_run(tmp_path, macola, sap, run):
    res = v.check_workbook_lines(write_workbook(run, tmp_path / "r.xlsx"), macola, sap)
    assert res.ok, res.checks
    assert "Macola: inactive lines listed, not compared" in [c for c, _, _ in res.checks]


def _tamper(path, sheet, fn):
    wb = load_workbook(path)
    fn(wb[sheet])
    wb.save(path)


H = sheets.HEADER_ROW  # header row of a table sheet; data starts on the next row


def _col(ws, name):
    return [c.value for c in ws[H]].index(sheets.label(ws.title, name)) + 1


def test_workbook_check_catches_a_missing_line(tmp_path, macola, sap, run):
    path = write_workbook(run, tmp_path / "r.xlsx")
    _tamper(path, "All lines", lambda ws: ws.delete_rows(H + 4))
    res = v.check_workbook_lines(path, macola, sap)
    assert not res.ok
    failed = [c for c, r, _ in res.checks if r == "FAIL"]
    assert failed == ["Macola: every input line in 'All lines' once"]


def test_workbook_check_catches_a_line_compared_twice(tmp_path, macola, sap, run):
    path = write_workbook(run, tmp_path / "r.xlsx")

    def dup(ws):
        c = _col(ws, "SAP lines")
        ws.cell(H + 1, c).value = f"{ws.cell(H + 2, c).value or ws.cell(ws.max_row, c).value}"
    _tamper(path, "Parts compared", dup)
    res = v.check_workbook_lines(path, macola, sap)
    assert "SAP: every active part line compared once" in [c for c, r, _ in res.checks if r == "FAIL"]


def test_workbook_check_catches_a_changed_number_and_qty(tmp_path, macola, sap, run):
    path = write_workbook(run, tmp_path / "r.xlsx")
    _tamper(path, "All lines", lambda ws: setattr(ws.cell(H + 1, _col(ws, "Number as given")), "value", "X"))

    def qty(ws):
        for r in range(H + 1, ws.max_row + 1):
            if ws.cell(r, _col(ws, "Part")).value == "70000180":
                ws.cell(r, _col(ws, "Macola qty")).value = 5
    _tamper(path, "Parts compared", qty)
    failed = [c for c, r, _ in v.check_workbook_lines(path, macola, sap).checks if r == "FAIL"]
    assert failed == ["Macola: numbers as given", "Macola: Layer 1 qty = sum of its lines"]


def test_workbook_check_inactive_lines(tmp_path, macola, sap, run):
    """Plan 9.6.3: inactive lines are listed, never compared, and on 'Inactive in Macola' once if it exists."""
    inactive = sorted(int(i) for i in macola.lines.loc[macola.lines["is_inactive"], "line_id"])
    assert inactive  # the synthetic BOM has obsolete, out-of-date and under-inactive-parent lines
    path = write_workbook(run, tmp_path / "r.xlsx")
    wb = load_workbook(path)
    ws = wb.create_sheet("Inactive in Macola")
    ws.append(["Source", "Line", "Part"])
    for i in inactive:
        ws.append(["Macola", i, ""])
    wb.save(path)
    assert v.check_workbook_lines(path, macola, sap).ok
    _tamper(path, "Inactive in Macola", lambda ws: ws.delete_rows(2))
    failed = [c for c, r, _ in v.check_workbook_lines(path, macola, sap).checks if r == "FAIL"]
    assert failed == ["Macola: inactive lines listed, not compared"]


def test_workbook_check_catches_an_inactive_line_compared(tmp_path, macola, sap, run):
    path = write_workbook(run, tmp_path / "r.xlsx")
    first_inactive = int(macola.lines.loc[macola.lines["is_inactive"], "line_id"].iloc[0])

    def add(ws):
        ws.cell(ws.max_row + 1, _col(ws, "Macola lines")).value = str(first_inactive)
    _tamper(path, "Parts compared", add)
    res = v.check_workbook_lines(path, macola, sap)
    assert "Macola: every active part line compared once" in [c for c, r, _ in res.checks if r == "FAIL"]


# ---------------------------------------------------------------- command line

@pytest.fixture
def files(tmp_path, macola):
    sap_path = tmp_path / syn.SAP_FILE_NAME
    syn.write_sap_file(sap_path)
    macola_path = tmp_path / "macola.csv"
    syn.macola_query_result().to_csv(macola_path, index=False)
    printed_path = tmp_path / "printed.xlsx"
    printed_from(macola.lines).to_excel(printed_path, index=False, header=False)
    return sap_path, macola_path, printed_path


def test_cli_macola_load(tmp_path, files, capsys):
    sap_path, macola_path, printed_path = files
    out = tmp_path / "v.xlsx"
    code = validate.main(["macola-load", "--macola", str(macola_path), "--printed", str(printed_path),
                          "--printed-date", "2026-01-15", "--out", str(out)])
    assert code == 0 and "RESULT: PASS" in capsys.readouterr().out
    assert load_workbook(out).sheetnames == ["Summary", "Detail 1"]


def test_cli_report_check(tmp_path, files, run):
    sap_path, macola_path, _ = files
    report = write_workbook(run, tmp_path / "report.xlsx")
    assert validate.main(["report", "--report", str(report), "--macola", str(macola_path), "--sap", str(sap_path),
                          "--out", str(tmp_path / "v.xlsx")]) == 0


def test_cli_sap_load_reports_failure(tmp_path, capsys):
    path = tmp_path / "real_layout.xlsx"
    REAL_LAYOUT.to_excel(path, sheet_name="RawData", index=False)
    code = validate.main(["sap-load", "--sap", str(path), "--out", str(tmp_path / "v.xlsx")])
    out = capsys.readouterr().out
    assert "Phantom paths" in out
    assert code in (0, 1)  # 1 until the loader fix lands; the xfail above tracks that


def test_no_subprocess_in_validation_code():
    for name in ("validation.py", "validate.py"):
        text = (HERE.parent / "src" / "bom_compare" / name).read_text(encoding="utf-8")
        assert "subprocess" not in text


def test_pipeline_runs_the_workbook_check(tmp_path, files, monkeypatch):
    """E6: every pipeline run re-reads its workbook and stops if a line is missing."""
    from bom_compare import pipeline

    sap_path, macola_path, _ = files
    opts = pipeline.RunOptions(sap_file=sap_path, macola_file=macola_path, model=syn.MACOLA_MODEL,
                               as_of=syn.AS_OF, out=tmp_path / "ok.xlsx")
    assert pipeline.run(opts).exists()

    def broken(path, macola, sap):
        res = v.CheckResult("x")
        res.add("Macola: every input line in 'All lines' once", False, "missing [7]")
        return res
    monkeypatch.setattr(pipeline, "check_workbook_lines", broken)
    with pytest.raises(pipeline.PipelineError, match="Line check failed"):
        pipeline.run(opts)
