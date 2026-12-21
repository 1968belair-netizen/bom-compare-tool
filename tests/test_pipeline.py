import datetime as dt

import re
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
    assert res.path.name.startswith(f"BOM_compare_{syn.MACOLA_MODEL}_900000100_")
    assert re.fullmatch(r"BOM_compare_.+_900000100_\d{8}_\d{6}\.xlsx", res.path.name)


def test_output_name_placeholder_and_windows_safe():
    from bom_compare.pipeline import output_name, output_path
    assert output_name("4FE-28-5PU-1Y", "100035061").startswith("BOM_compare_4FE-28-5PU-1Y_100035061_")
    n = output_name('4FE/28:5?', "")
    assert "NOZMAV" in n and not any(c in n for c in '/:?*"<>|\\ ')
    seen = []
    p = output_path(None, "M1", {}, "", seen.append)
    assert "NOZMAV" in p.name and seen and "WARNING" in seen[0]
    assert output_path(None, "M1", {"file_material": "100036126"}).name.startswith("BOM_compare_M1_100036126_")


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
    sheets["Overrides"] = pd.DataFrame([["Macola", "70000120", "Yes", "jacob", ""]],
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


# --- review of the first real report (jacob, 2026-12-03) ------------------------------

def test_kit_contents_are_review_not_missing(files, tmp_path):
    from bom_compare import findings as F
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    t = res.run.side_by_side
    status = dict(zip(t["Part"], t["Status"]))
    # 70000110 GRP,CYL HEAD and subassembly 70000102 are single parts (kits) in SAP
    for p in ("70000103", "70000104", "70000105", "70000111", "70000112"):
        assert status[p] == F.KIT_CONTENTS, p
    assert status["70000110"] == F.SAP_KIT and status["70000102"] == F.SAP_KIT
    row = t[t["Part"] == "70000111"].iloc[0]
    assert row["Severity"] == "Review" and "Inside SAP kit 000000000070000110" in row["Note"]
    assert sorted(res.run.kits) == [("70000102", "000000000070000102", 3), ("70000110", "000000000070000110", 2)]


def test_main_findings_on_summary(files, tmp_path):
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    wb = load_workbook(res.path)
    col_a = [c.value for c in wb["Summary"]["A"]]
    assert col_a.index("Main findings") < col_a.index("Run")
    from bom_compare.report import main_findings
    found = {label: (sev, n) for label, sev, n, _ in main_findings(res.run)}
    assert found["Packaging lines for separate review: 2"] == ("Review", 2)
    assert found["Kits: Macola group = one SAP kit (contents not in export)"] == ("Review", 5)
    assert found["Empty phantoms on physical parts"][1] == 1
    assert found["SAP uses a part obsolete in Macola"] == ("High", 2)
    assert found["Old and replacement part both on the Macola BOM"][1] == 1
    assert "Packaging lines for separate review: 2" in col_a


def test_part_types_sheet_read_back(files, tmp_path):
    first = run(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx"))
    pt = read_report_sheet(first, "Part types", as_text=True)
    assert list(pt.columns)[:3] == ["part_type", "macola_patterns", "sap_patterns"] and len(pt) == 41
    wb = load_workbook(first)
    ws = wb["Part types"]
    ws.append(["Bracket", "BRACKET", "bracket", "added by jacob"])
    wb.save(first)
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], previous_report=first,
                              out=tmp_path / "2.xlsx"))
    t = res.run.side_by_side
    assert t.loc[t["Part"] == "70000180", "Part type"].iloc[0] == "Bracket"
    assert len(read_report_sheet(res.path, "Part types")) == 42  # carried forward


def test_compare_old_part_override(files, tmp_path):
    from bom_compare import findings as F
    first = run(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "1.xlsx"))
    t = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "a.xlsx")).run.anomalies
    assert "Only the replacement is compared" in t.loc[t["Type"] == F.OLD_AND_REPLACEMENT, "Detail"].iloc[0]
    wb = load_workbook(first)
    wb["Overrides"].append(["Macola", "700001-85", "", "compare it", "Y"])
    wb.save(first)
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], previous_report=first,
                              out=tmp_path / "2.xlsx"))
    an = res.run.anomalies
    assert "Both compared" in an.loc[an["Type"] == F.OLD_AND_REPLACEMENT, "Detail"].iloc[0]


def test_raw_data_never_changed_in_the_export(files, tmp_path):
    """Rule 0 (jacob 2026-12-03): every part number and description in the export is exactly as given."""
    from bom_compare.macola_loader import load_macola_frame
    from bom_compare.sap_loader import load_sap_file
    res = run_full(RunOptions(sap_file=files[0], macola_file=files[1], out=tmp_path / "r.xlsx"))
    mac = load_macola_frame(pd.read_csv(files[1], dtype=str, keep_default_na=False)).lines
    sap = load_sap_file(files[0]).lines
    raw_desc = {str(d) for d in pd.concat([mac["description"], sap["description"]])}
    raw_num = {str(n) for n in pd.concat([mac["part_original"], sap["part_original"]])}
    # the Macola description is desc_1 and desc_2 joined by a space, each as given
    src = pd.read_csv(files[1], dtype=str, keep_default_na=False)
    assert {" ".join(x for x in (a.strip(), b.strip()) if x) for a, b in zip(src["desc_1"], src["desc_2"])} \
        == set(mac["description"])
    desc_cols = {"Macola description", "SAP description", "Description", "Macola group", "SAP group"}
    num_cols = {"Macola number", "SAP number", "Number as given", "Suggested match"}
    checked = 0
    for sheet in ("Side by side", "Parts compared", "Discrepancies", "Group map", "Unmatched parts",
                  "Anomalies", "Inactive in Macola", "All lines"):
        frame = read_report_sheet(res.path, sheet, as_text=True)
        for col in frame.columns:
            if col in desc_cols:
                want, split = raw_desc, "; "
            elif col in num_cols:
                want, split = raw_num, None
            else:
                continue
            for cell in frame[col]:
                if not cell:
                    continue
                values = [cell] if cell in want else (cell.split(split) if split else
                                                      [v for part in cell.split("; ") for v in part.split(", ")])
                for v in values:
                    assert v in want, f"{sheet}!{col}: {v!r} is not in the input"
                    checked += 1
    assert checked > 200


def test_live_run_info_shows_settings_source_and_driver(files, tmp_path, monkeypatch, macola):
    """Run info says where the Macola settings came from and which ODBC driver was used (mocked SQL)."""
    from bom_compare import macola_sql

    monkeypatch.setattr(macola_sql, "_config_places", lambda: [tmp_path])

    def fake_load_model(model, as_of=None, cfg=None, **_kw):
        cfg["driver"] = macola_sql.pick_driver(["SQL Server", "ODBC Driver 18 for SQL Server"])
        macola.model = model
        return macola

    monkeypatch.setattr(macola_sql, "load_model", fake_load_model)
    res = run_full(RunOptions(sap_file=files[0], live_model="TST-100-SYN", out=tmp_path / "r.xlsx"))
    info = dict(res.run.run_info)
    assert info["Macola settings"] == "built-in"
    assert info["Macola server"] == "BITZERSQL" and info["Macola database"] == "010"
    assert info["ODBC driver"] == "ODBC Driver 18 for SQL Server"

    (tmp_path / "config.local.ini").write_text("[macola]\nserver = NEWSQL\n", encoding="utf-8")
    res = run_full(RunOptions(sap_file=files[0], live_model="TST-100-SYN", out=tmp_path / "r2.xlsx"))
    info = dict(res.run.run_info)
    assert info["Macola settings"].startswith("config.local.ini") and info["Macola server"] == "NEWSQL"
