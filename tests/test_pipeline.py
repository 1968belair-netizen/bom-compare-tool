import datetime as dt

import pandas as pd
import pytest
from openpyxl import load_workbook

import synthetic_boms as syn
from bom_compare import pipeline
from bom_compare.sheets import read_report_sheet, read_report_sheets
from bom_compare.pipeline import PipelineError, RunOptions, parse_date, run, run_full


@pytest.fixture
def files(tmp_path):
    sap_path = tmp_path / syn.SAP_FILE_NAME
    syn.sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
    mac_path = tmp_path / "macola.csv"
    syn.macola_query_result().to_csv(mac_path, index=False)
    return sap_path, mac_path


def test_run_returns_workbook_path(files, tmp_path):
    sap_path, mac_path = files
    out = run(RunOptions(sap_file=sap_path, macola_file=mac_path, out=tmp_path / "o" / "r.xlsx"))
    assert out == tmp_path / "o" / "r.xlsx" and out.exists()
    assert load_workbook(out).sheetnames[0] == "Summary"


def test_model_from_sap_file_name_and_default_name(files, tmp_path):
    sap_path, mac_path = files
    res = run_full(RunOptions(sap_file=sap_path, macola_file=mac_path, out=tmp_path))
    assert res.run.summary["model"] == syn.MACOLA_MODEL
    assert res.path.parent == tmp_path
    assert res.path.name.startswith(f"{syn.MACOLA_MODEL}_vs_SAP_900000100_")


def test_progress_messages(files, tmp_path):
    seen = []
    run(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx", progress=seen.append))
    assert seen[0].startswith("Reading") and seen[-1] == "Done."


def test_as_of_recorded(files, tmp_path):
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx",
                              as_of="2026-11-30"))
    assert dict(res.run.run_info)["As-of date"] == "2026-11-30"
    assert res.run.summary["as_of"] == "2026-11-30"


def test_previous_report_round_trip(files, tmp_path):
    first = run(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx"))
    sheets = read_report_sheets(first, ["Cross-reference", "Overrides", "Unit map"], as_text=True)
    sheets["Cross-reference"] = pd.DataFrame(
        [["70000106", "70000107", "Y", "jacob", "same M8x16 screw"]],
        columns=sheets["Cross-reference"].columns)
    sheets["Overrides"] = pd.DataFrame([["Macola", "70000120", "Yes", "jacob"]],
                                       columns=sheets["Overrides"].columns)
    um = sheets["Unit map"]
    sheets["Unit map"] = pd.concat([um, pd.DataFrame([["FT", "M", "0.3048", "convert", "added"]],
                                                     columns=um.columns)], ignore_index=True)
    with pd.ExcelWriter(first) as w:
        for name, frame in sheets.items():
            frame.to_excel(w, sheet_name=name, index=False)
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "2.xlsx",
                              previous_report=first))
    assert res.run.crossref.iloc[0]["SAP part"] == "70000107"
    assert res.run.overrides.iloc[0]["Part"] == "70000120"
    assert ("FT", "M", 0.3048, "convert", "added") in res.run.unit_map.rows
    again = read_report_sheet(res.path, "Cross-reference", as_text=True)
    assert again.iloc[0]["Macola part"] == "70000106"  # carried forward to the next report


def test_errors_are_plain(files, tmp_path):
    with pytest.raises(PipelineError, match="not found"):
        run(RunOptions(sap_file=tmp_path / "nope.xlsx", macola_file=files[1]))
    with pytest.raises(PipelineError, match="either"):
        run(RunOptions(sap_file=files[0]))
    with pytest.raises(PipelineError, match="either"):
        run(RunOptions(sap_file=files[0], macola_file=files[1], live_model="X"))
    with pytest.raises(PipelineError, match="YYYY-MM-DD"):
        run(RunOptions(sap_file=files[0], macola_file=files[1], as_of="yesterday"))


def test_live_model_uses_macola_sql(files, tmp_path, monkeypatch, macola):
    calls = []

    class FakeSql:
        @staticmethod
        def load_model(model, as_of):
            calls.append((model, as_of))
            macola.model = model
            return macola

    monkeypatch.setattr(pipeline, "_optional", lambda name: FakeSql if name == "macola_sql" else None)
    out = run(RunOptions(sap_file=files[0], live_model="TST-100-SYN", as_of=dt.date(2026, 12, 1),
                         out=tmp_path / "r.xlsx"))
    assert out.exists() and calls == [("TST-100-SYN", dt.date(2026, 12, 1))]


def test_live_model_missing_module_is_plain_error(files, monkeypatch):
    monkeypatch.setattr(pipeline, "_optional", lambda name: None)
    with pytest.raises(PipelineError, match="not in this build"):
        run(RunOptions(sap_file=files[0], live_model="X"))


def test_layer2_stub_is_wired(files, tmp_path, monkeypatch):
    """Layer 2 modules are called when present (stubbed until Package B merges)."""
    from bom_compare import report as rp

    class Matching:
        @staticmethod
        def match_parts(macola_lines, sap_lines):
            return pd.DataFrame([["70000106", "70000107", "Cross-reference", 1, "Confirmed", ""]],
                                columns=rp.PART_MATCH_COLUMNS)

    class Groups:
        @staticmethod
        def match_groups(macola_lines, sap_lines, part_matches):
            assert len(part_matches) == 1
            return pd.DataFrame([["70000100", "70000100", "70800100", "000000000070800100",
                                  "Same contents, different number", "Review", "Group", "Phantom", ""]],
                                columns=rp.GROUP_MAP_COLUMNS)

    mods = {"matching": Matching, "groups": Groups}
    monkeypatch.setattr(pipeline, "_optional", lambda name: mods.get(name))
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    assert res.run.layer2_built and len(res.run.group_map) == 1
    gm = read_report_sheet(res.path, "Group map", as_text=True)
    assert gm.iloc[0]["Status"] == "Same contents, different number"


def test_file_open_in_excel(files, tmp_path, monkeypatch):
    def locked(*a, **k):
        raise PermissionError("locked")

    monkeypatch.setattr(pipeline, "write_workbook", locked)
    with pytest.raises(PipelineError, match="open in Excel"):
        run(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))


def test_parse_date():
    assert parse_date("12/03/2026") == dt.date(2026, 12, 3)
    assert parse_date(dt.datetime(2026, 12, 3, 9)) == dt.date(2026, 12, 3)


def _sap_with_header_qty(path, qty: int):
    header = pd.DataFrame([["S", "Order:", "90000001"], ["S", "Quantity:", f"   {qty} PC"]])
    with pd.ExcelWriter(path) as w:
        syn.sap_rawdata().to_excel(w, sheet_name="RawData", index=False)
        header.to_excel(w, sheet_name="RawHeader", index=False, header=False)


def test_order_qty_from_rawheader_by_default(files, tmp_path):
    _sap_with_header_qty(files[0], 2)
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    info = dict(res.run.run_info)
    assert info["SAP order quantity used"].startswith("2") and "RawHeader" in info["SAP order quantity used"]


def test_order_qty_given_overrides_rawheader(files, tmp_path):
    _sap_with_header_qty(files[0], 2)
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx", order_qty=1))
    assert dict(res.run.run_info)["SAP order quantity used"] == "1 (given by the user)"


def test_order_qty_default_one_without_rawheader(files, tmp_path):
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    assert dict(res.run.run_info)["SAP order quantity used"].startswith("1")


def test_other_model_phantom_contents_matched_to_this_models_group(files, tmp_path):
    """jacob 2026-12-03: SAP 'Housing TSTU-100' (another model) holds Macola 70000100 except the screw."""
    from bom_compare.order_issues import OTHER_MODEL, OTHER_MODEL_MATCH
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    gm = res.run.group_map
    hit = gm[gm["Status"] == OTHER_MODEL_MATCH]
    assert list(hit["Macola number"]) == ["70000100"] and list(hit["SAP number"]) == ["000000000070800500"]
    assert hit.iloc[0]["Severity"] == "Review" and "TSTU-100" in hit.iloc[0]["Detail"]
    assert "70000106" in hit.iloc[0]["Detail"] and "70000108" in hit.iloc[0]["Detail"]  # only the screw differs
    an = res.run.anomalies
    assert list(an.loc[an["Type"] == OTHER_MODEL_MATCH, "Part"]) == ["70800500"]
    assert "70800500" in set(an.loc[an["Type"] == OTHER_MODEL, "Part"])  # still an order issue
    # the normal Group map row for Macola 70000100 is still there (the extra row adds, never replaces)
    own = gm[(gm["Macola number"] == "70000100") & (gm["Status"] != OTHER_MODEL_MATCH)]
    assert len(own) == 1 and own.iloc[0]["SAP number"] != "000000000070800500"
    gmap = read_report_sheet(res.path, "Group map", as_text=True)
    assert OTHER_MODEL_MATCH in set(gmap["Status"])


def test_model_equivalences_table_round_trip(files, tmp_path):
    from openpyxl import load_workbook as lw
    from bom_compare.order_issues import EQUIV_HEADER, MODEL_EQUIVALENCES
    first = run(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx"))
    wb = lw(first)
    ws = wb["Run info"]
    col_a = [c.value for c in ws["A"]]
    r = col_a.index(MODEL_EQUIVALENCES) + 1
    assert (ws.cell(r + 1, 1).value, ws.cell(r + 1, 2).value) == EQUIV_HEADER
    assert ws.cell(r + 2, 1).value is None  # empty by default
    ws.cell(r + 2, 1, "TSTU-100")
    ws.cell(r + 2, 2, "TST-100")
    wb.save(first)
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], previous_report=first,
                              out=tmp_path / "2.xlsx"))
    assert "70800500" not in {p.part for p in res.run.other_model}
    assert res.run.model_equivalences == [("TSTU-100", "TST-100")]
    assert dict(res.run.run_info)["Model equivalences used"] == "TSTU-100 = TST-100"
    ws2 = lw(res.path)["Run info"]
    col_a = [c.value for c in ws2["A"]]
    assert ws2.cell(col_a.index(MODEL_EQUIVALENCES) + 3, 1).value == "TSTU-100"  # carried forward
