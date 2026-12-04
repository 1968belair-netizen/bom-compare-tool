"""Raw source tabs (jacob 2026-12-04): the inputs copied into the report as read, linked from the line numbers."""

import datetime as dt
import decimal

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook

import synthetic_boms as syn
from bom_compare import macola_sql, pipeline, raw_sheets
from bom_compare import report as rp
from bom_compare.normalize import to_text
from bom_compare.pipeline import RunOptions, run_full
from bom_compare.sheets import label

from tests.test_macola_sql import FakeConnection

D = decimal.Decimal


# ---------------------------------------------------------------- inputs with awkward values

def tricky_sap_file(path):
    """The synthetic SAP export, with leading zeros, padded text, numbers in code columns, a date,
    a text that looks like a formula and an empty row inside the data."""
    syn.write_sap_file(path)
    wb = load_workbook(path)
    ws = wb["RawData"]
    head = [c.value for c in ws[1]]
    col = {h: i + 1 for i, h in enumerate(head)}
    ws.cell(row=2, column=col["Material Description"], value="  Housing TST-100   ")  # padded text
    ws.cell(row=3, column=col["Requirement Quantity"], value=2.5)  # a real number
    ws.cell(row=4, column=col["Item number of reservation"], value=7)  # number in a code column
    ws.cell(row=5, column=col["Batch"], value="=1+1").data_type = "s"  # text that looks like a formula
    ws.cell(row=5, column=col["Storage Location"], value="0042")
    ws.cell(row=6, column=col["Requirements date"], value=dt.datetime(2026, 12, 3))
    ws.cell(row=7, column=col["Change Number"], value=123456789012)  # no scientific notation
    wb.save(path)
    return path


def tricky_macola_frame() -> pd.DataFrame:
    """The synthetic query result typed the way pyodbc returns it (Decimal, datetime, int, padded char)."""
    frame = syn.macola_query_result().astype(object)
    frame["qty_per_parent"] = [D(str(v)).quantize(D("0.000001")) for v in frame["qty_per_parent"]]
    frame["qty_extended"] = [D(str(v)).quantize(D("0.000001")) for v in frame["qty_extended"]]
    frame.loc[0, "desc_1"] = frame.loc[0, "desc_1"] + "      "  # char padding as returned
    frame.loc[1, "controlled_fg"] = "N  "
    frame.loc[2, "prod_cat"] = "007"
    frame["desc_2"] = [v if v else None for v in frame["desc_2"]]
    return frame


@pytest.fixture
def sap_path(tmp_path):
    return tricky_sap_file(tmp_path / syn.SAP_FILE_NAME)


@pytest.fixture
def live_result(sap_path, tmp_path, monkeypatch):
    """A 'live' run: the Macola query result comes through macola_sql.load_model on a fake connection."""
    frame = tricky_macola_frame()

    def fake_live(model, as_of):
        cfg = macola_sql.built_in_config()
        bom = macola_sql.load_model(model, as_of, connection=FakeConnection(frame), cfg=cfg)
        return bom, macola_sql.settings_lines(dict(cfg, driver="ODBC Driver 18 for SQL Server"))

    monkeypatch.setattr(pipeline, "_load_live", fake_live)
    res = run_full(RunOptions(sap_file=sap_path, live_model=syn.MACOLA_MODEL, as_of=syn.AS_OF,
                              out=tmp_path / "o" / "r.xlsx"))
    return res, frame


def _tab_rows(ws, first_row, width):
    return [[ws.cell(row=r, column=c).value for c in range(1, width + 1)]
            for r in range(first_row, ws.max_row + 1)]


def _expected(v, header, code=True):
    """What the raw tab must hold for an input value: text exactly, numbers in code columns as text."""
    if v is None or v is pd.NaT or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, pd.Timestamp):
        v = v.to_pydatetime()
    if code and raw_sheets.is_code_column(header) and isinstance(v, (int, float, D)) and not isinstance(v, bool):
        if isinstance(v, D):
            return str(int(v)) if v == v.to_integral_value() else format(v.normalize(), "f")
        return str(int(v)) if float(v).is_integer() else repr(v)
    if isinstance(v, D):
        return float(v)
    return v


# ---------------------------------------------------------------- the tabs equal the inputs

def test_sheet_order_raw_tabs_before_run_info(live_result):
    res, _ = live_result
    names = load_workbook(res.path, read_only=True).sheetnames
    assert names[:4] == ["Summary", "Findings for SAP team", "Side by side", "Discrepancies"]
    assert names[-4:] == [rp.MACOLA_RAW, rp.SAP_RAW, rp.SAP_HEADER_RAW, "Run info"]
    assert names == rp.SHEET_ORDER


def test_sap_raw_tab_equals_rawdata_cell_by_cell(live_result, sap_path):
    res, _ = live_result
    src = load_workbook(sap_path)["RawData"]
    src_rows = [list(r) for r in src.iter_rows(values_only=True)]
    ws = load_workbook(res.path)[rp.SAP_RAW]
    header = [c.value for c in ws[raw_sheets.HEADER_ROW]]
    assert header == src_rows[0]  # original headers, original order
    data = _tab_rows(ws, raw_sheets.HEADER_ROW + 1, len(header))
    assert len(data) == len(src_rows) - 1 == res.run.summary["sap_lines"]
    for r, (want_row, got_row) in enumerate(zip(src_rows[1:], data)):
        for h, want, got in zip(header, want_row, got_row):
            assert got == _expected(want, h), f"row {r + 1}, column {h}: {want!r} -> {got!r}"
    col = {h: i for i, h in enumerate(header)}
    assert data[0][col["Material"]] == "000000000070800100"  # leading zeros kept
    assert data[0][col["Material Description"]] == "  Housing TST-100   "  # padding kept
    assert data[0][col["Order level"]] == " 1"
    assert data[1][col["Requirement Quantity"]] == 2.5
    assert data[2][col["Item number of reservation"]] == "7"
    assert data[3][col["Batch"]] == "=1+1" and data[3][col["Storage Location"]] == "0042"
    assert data[4][col["Requirements date"]] == dt.datetime(2026, 12, 3)
    assert data[5][col["Change Number"]] == "123456789012"


def test_raw_tabs_store_text_as_text_and_no_formulas(live_result):
    res, _ = live_result
    wb = load_workbook(res.path)
    for title in (rp.MACOLA_RAW, rp.SAP_RAW, rp.SAP_HEADER_RAW):
        ws = wb[title]
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", f"{title}!{c.coordinate} is a formula"
                assert c.fill.fgColor.rgb in (None, "00000000"), f"{title}!{c.coordinate} has a colour"
                if isinstance(c.value, str) and c.row > raw_sheets.HEADER_ROW:
                    assert c.number_format == "@"


def test_sap_header_raw_tab_equals_rawheader(live_result, sap_path):
    res, _ = live_result
    src_rows = [list(r) for r in load_workbook(sap_path)["RawHeader"].iter_rows(values_only=True)]
    ws = load_workbook(res.path)[rp.SAP_HEADER_RAW]
    got = _tab_rows(ws, raw_sheets.HEADER_ROW, len(src_rows[0]))
    assert got == [[_expected(v, "", code=False) for v in r] for r in src_rows]


def test_macola_raw_tab_equals_query_result_cell_by_cell(live_result):
    res, frame = live_result
    ws = load_workbook(res.path)[rp.MACOLA_RAW]
    header = [c.value for c in ws[raw_sheets.HEADER_ROW]]
    assert header == list(frame.columns)  # query's column names and order
    data = _tab_rows(ws, raw_sheets.HEADER_ROW + 1, len(header))
    assert len(data) == len(frame) == res.run.summary["macola_lines"]
    for r, (want_row, got_row) in enumerate(zip(frame.itertuples(index=False), data)):
        for h, want, got in zip(header, want_row, got_row):
            assert got == _expected(want, h), f"row {r + 1}, column {h}: {want!r} -> {got!r}"
    col = {h: i for i, h in enumerate(header)}
    assert data[0][col["desc_1"]] == "GRP,HSG,TST-100,AIR      "  # padding as returned
    assert data[1][col["controlled_fg"]] == "N  "
    assert data[2][col["prod_cat"]] == "007"  # leading zero kept
    assert data[1][col["component"]] == "700001-01"  # dashes kept
    assert data[0][col["line_id"]] == "1000"  # id as text
    # inactive / obsolete lines are on the tab too
    assert sorted(frame["activity_fg"]) == sorted(row[col["activity_fg"]] for row in data)
    assert "O" in {row[col["activity_fg"]] for row in data}


def test_raw_tab_notes_and_layout(live_result):
    res, _ = live_result
    wb = load_workbook(res.path)
    mac = wb[rp.MACOLA_RAW]
    note = mac["A1"].value
    for part in ("live read-only SQL", "server BITZERSQL", "database 010", f"model {syn.MACOLA_MODEL}",
                 "as-of 2026-12-03", "run 20"):
        assert part in note
    assert mac["A2"].value.startswith(f"{len(res.run.all_lines[res.run.all_lines['Source'] == 'Macola'])} rows")
    sap = wb[rp.SAP_RAW]
    assert syn.SAP_FILE_NAME in sap["A1"].value and "sheet 'RawData'" in sap["A1"].value
    assert "file date 20" in sap["A1"].value
    assert sap["A2"].value.startswith("34 rows")
    for ws in (mac, sap):
        assert ws.freeze_panes == f"A{raw_sheets.HEADER_ROW + 1}"
        assert ws.auto_filter.ref.startswith(f"A{raw_sheets.HEADER_ROW}:")


def test_summary_line_check_for_raw_tabs(live_result):
    res, _ = live_result
    info = dict(res.run.run_info)
    check = info["Line check raw tabs"]
    assert check.startswith("OK: ")
    assert f"'{rp.MACOLA_RAW}' 33 rows = 33 Macola input lines" in check
    assert f"'{rp.SAP_RAW}' 34 rows = 34 SAP input lines" in check
    summary = [c.value for row in load_workbook(res.path)["Summary"].iter_rows() for c in row]
    assert "Line check raw tabs" in summary and check in summary


def test_raw_line_check_fails_when_counts_differ(live_result):
    res, _ = live_result
    tabs = res.run.raw_sheets
    short = raw_sheets.RawSheet(rp.SAP_RAW, tabs[1].columns, tabs[1].rows[:-1])

    class Bom:
        def __init__(self, n):
            self.raw_row_count, self.lines = n, list(range(n))

    label_, msg = rp.raw_line_check([tabs[0], short], Bom(33), Bom(34))
    assert label_ == "Line check raw tabs" and msg.startswith("FAIL") and "33 rows ≠ 34" in msg


# ---------------------------------------------------------------- links

def _link_row(cell, title):
    target = cell.hyperlink.target if cell.hyperlink is not None else None
    assert target and target.startswith(f"#'{title}'!A"), f"{cell.coordinate}: {target}"
    return int(target.rsplit("!A", 1)[1])


def _number_on_raw(wb, title, number_col, row):
    ws = wb[title]
    header = [c.value for c in ws[raw_sheets.HEADER_ROW]]
    return ws.cell(row=row, column=header.index(number_col) + 1).value


def test_all_lines_links_point_to_the_right_raw_rows(live_result):
    res, _ = live_result
    wb = load_workbook(res.path)
    ws = wb["All lines"]
    h = 3
    header = [c.value for c in ws[h]]
    src_i, line_i = header.index(label("All lines", "Source")), header.index(label("All lines", "Line"))
    given_i = header.index(label("All lines", "Number as given"))
    seen = {"Macola": 0, "SAP": 0}
    for r in range(h + 1, ws.max_row + 1):
        source = ws.cell(row=r, column=src_i + 1).value
        line = ws.cell(row=r, column=line_i + 1)
        title, number_col = (rp.MACOLA_RAW, "component") if source == "Macola" else (rp.SAP_RAW, "Material")
        row = _link_row(line, title)
        assert row == raw_sheets.HEADER_ROW + line.value
        assert to_text(_number_on_raw(wb, title, number_col, row)) == to_text(ws.cell(row=r, column=given_i + 1).value)
        seen[source] += 1
    assert seen == {"Macola": 33, "SAP": 34}


def test_side_by_side_and_discrepancy_links(live_result):
    res, _ = live_result
    wb = load_workbook(res.path)
    lines = {(s, int(l)): to_text(n) for s, l, n in
             res.run.all_lines[["Source", "Line", "Number as given"]].itertuples(index=False)}

    ws = wb["Side by side"]
    h = 4
    header = [c.value for c in ws[h]]
    checked = 0
    for source, col, title, number_col in (("Macola", "Macola line", rp.MACOLA_RAW, "component"),
                                           ("SAP", "SAP line", rp.SAP_RAW, "Material")):
        ci = header.index(label("Side by side", col)) + 1
        for r in range(h + 1, ws.max_row + 1):
            cell = ws.cell(row=r, column=ci)
            if cell.value in (None, ""):
                assert cell.hyperlink is None
                continue
            row = _link_row(cell, title)
            assert row == raw_sheets.HEADER_ROW + int(cell.value)
            assert to_text(_number_on_raw(wb, title, number_col, row)) == lines[(source, int(cell.value))]
            checked += 1
    assert checked > 50

    ws = wb["Discrepancies"]
    h = 3
    header = [c.value for c in ws[h]]
    checked = 0
    for source, col, title, number_col in (("Macola", "Macola lines", rp.MACOLA_RAW, "component"),
                                           ("SAP", "SAP lines", rp.SAP_RAW, "Material")):
        ci = header.index(label("Discrepancies", col)) + 1
        for r in range(h + 1, ws.max_row + 1):
            cell = ws.cell(row=r, column=ci)
            first = str(cell.value or "").split(",")[0].strip()
            if not first:
                continue
            row = _link_row(cell, title)
            assert row == raw_sheets.HEADER_ROW + int(first)
            assert to_text(_number_on_raw(wb, title, number_col, row)) == lines[(source, int(first))]
            checked += 1
    assert checked > 5


# ---------------------------------------------------------------- unit level

def test_write_sheet_keeps_values_and_types():
    raw = raw_sheets.RawSheet(
        "Macola export (raw)", ["comp_item_no", "qty_per_par", "effectivity_dt", "seq_no", "lvl"],
        [["0700001-01                    ", D("0.085000"), dt.datetime(2025, 6, 1), 10, 2],
         [None, None, None, None, None],
         ["=SUM(A1)", D("2"), None, 20, 3]],
        notes=["Source: test", "3 rows"])
    wb = Workbook()
    raw_sheets.write_sheet(wb, raw)
    ws = wb["Macola export (raw)"]
    assert ws["A4"].value == "0700001-01                    " and ws["A4"].number_format == "@"
    assert float(ws["B4"].value) == 0.085 and ws["C4"].value == dt.datetime(2025, 6, 1)
    assert ws["D4"].value == "10" and ws["E4"].value == 2  # seq_no is a code, lvl a number
    assert all(ws.cell(row=5, column=c).value is None for c in range(1, 6))  # empty row kept
    assert ws["A6"].value == "=SUM(A1)" and ws["A6"].data_type == "s"
    assert raw.tab_row(1) == 4 and raw.tab_row(3) == 6 and raw.tab_row(4) is None


def test_is_code_column():
    for h in ("Material", "BOM Item", "Plant", "Order path", "component", "parent", "line_id", "prod_cat",
              "Change Number", "Storage Location", "sort_key"):
        assert raw_sheets.is_code_column(h), h
    for h in ("Requirement Quantity", "Order level", "qty_per_parent", "lvl", "effectivity_dt",
              "Requirements date", "scrap_factor", "desc_1"):
        assert not raw_sheets.is_code_column(h), h
