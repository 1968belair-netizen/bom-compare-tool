import pandas as pd
import pytest
from openpyxl import load_workbook

import synthetic_boms as syn
from bom_compare import report as rp
from bom_compare.report import NoSilentDropsError, check_no_drops, run_comparison, write_workbook
from bom_compare.units import UnitMap


def test_no_silent_drops(run, macola, sap):
    assert len(run.all_lines) == len(macola.lines) + len(sap.lines)
    checks = dict(run.run_info)
    assert checks["Line check Macola"].startswith("OK")
    assert checks["Line check SAP"].startswith("OK")


def test_drop_is_detected(run, macola, sap):
    with pytest.raises(NoSilentDropsError):
        check_no_drops(macola, sap, run.all_lines.iloc[1:], run.side_by_side)
    with pytest.raises(NoSilentDropsError):
        check_no_drops(macola, sap, run.all_lines, run.side_by_side.iloc[1:])
    with pytest.raises(NoSilentDropsError):
        check_no_drops(macola, sap, run.all_lines, run.side_by_side, tree=run.tree.iloc[1:])


def test_no_macola_warnings_on_clean_synthetic_query(run):
    assert not any(k == "WARNING" and "Macola" in v for k, v in run.run_info)


# ---------------------------------------------------------------- Side by side

def test_side_by_side_lists_every_line_once(run, macola, sap):
    inactive = rp.inactive_line_ids(macola.lines)
    assert inactive  # the fixture has inactive Macola lines
    for col, bom, skip in (("Macola line", macola, inactive), ("SAP line", sap, set())):
        ids = [int(v) for v in run.tree[col] if v != ""]
        assert sorted(ids) == sorted(set(bom.lines["line_id"].astype(int)) - skip)


def test_side_by_side_aligns_matched_parts(run):
    t = run.tree
    paired = t[(t["Macola line"] != "") & (t["SAP line"] != "")]
    assert len(paired) > 0
    for _, r in paired.iterrows():
        m = r["Macola number"].replace("-", "")
        assert r["SAP number"].lstrip("0") == m
    motor = t[t["Macola number"] == "700001-30"].iloc[0]
    assert motor["SAP number"] == "000000000070000130"  # original numbers on both sides
    assert motor["Status"] == "Match"


def test_side_by_side_children_follow_parents(run):
    t = run.tree.reset_index(drop=True)
    pos = t.index[t["Macola number"] == "70000102"][0]
    assert list(t.loc[pos + 1:pos + 3, "Macola number"]) == ["700001-03", "70000104", "70000105"]
    assert list(t.loc[pos + 1:pos + 3, "Lvl"]) == [3, 3, 3]


def test_side_by_side_type_differs_and_groups(run):
    t = run.tree.set_index("Macola number", drop=False)
    assert t.loc["70000102", "Status"] == rp.TYPE_DIFFERS  # subassembly vs single part
    assert t.loc["70000110", "Status"] == rp.TYPE_DIFFERS  # GRP vs single line
    assert t.loc["70000100", "Status"] == rp.GROUP_ONLY_MACOLA
    sap_only = run.tree[run.tree["Macola line"] == ""]
    assert rp.GROUP_ONLY_SAP in set(sap_only["Status"])


def test_side_by_side_extra_duplicate_line(run):
    washers = run.tree[run.tree["Macola number"] == "70000122"]
    assert len(washers) == 2
    assert rp.EXTRA_LINE in set(washers["Status"])


def test_cross_reference_pairs_lines(macola, sap):
    pm = pd.DataFrame([["70000106", "70000107", "Cross-reference", 1.0, "Confirmed", "user"]],
                      columns=rp.PART_MATCH_COLUMNS)
    r = run_comparison(macola, sap, part_matches=pm, group_map=pd.DataFrame(columns=rp.GROUP_MAP_COLUMNS))
    row = r.tree[r.tree["Macola number"] == "70000106"].iloc[0]
    assert row["SAP number"] == "000000000070000107"
    assert r.layer2_built


# ---------------------------------------------------------------- inactive lines

def test_inactive_group_and_children_listed(run, macola, sap):
    inactive = run.inactive.set_index("Macola number")
    assert {"70000165", "70000166"} <= set(inactive.index)  # obsolete group + its child
    assert "under inactive parent" in inactive.loc["70000166", "Reason"]
    assert "70000165" not in set(run.tree["Macola number"])
    assert len(run.inactive) == len(rp.inactive_line_ids(macola.lines))
    assert len(run.all_lines) == macola.raw_row_count + sap.raw_row_count
    roles = run.all_lines[run.all_lines["Number as given"] == "70000166"]["Role"]
    assert roles.iloc[0].startswith("Inactive")


def test_sap_part_inactive_in_macola_is_a_finding(run):
    row = run.inactive[run.inactive["Macola number"] == "70000195"].iloc[0]
    assert row["In SAP (active)"] == "Yes" and row["Finding"]
    l1 = run.side_by_side.set_index("Part")
    assert l1.loc["70000195", "Status"] == "Inactive in Macola"


# ---------------------------------------------------------------- workbook

def test_workbook_sheets_and_layout(run, tmp_path):
    path = write_workbook(run, tmp_path / "out" / "report.xlsx")
    wb = load_workbook(path)
    assert wb.sheetnames == rp.SHEET_ORDER
    assert wb.sheetnames[0] == "Summary"
    for ws in wb.worksheets:
        assert ws.page_setup.fitToWidth == 1
        assert ws.sheet_properties.pageSetUpPr.fitToPage
        if ws.title not in ("Summary", "Run info"):
            assert ws.page_setup.orientation == "landscape"
            assert ws.freeze_panes in ("A2", "B3")
    ws = wb["Parts compared"]
    assert ws.auto_filter.ref.startswith("A1:")
    assert ws.max_row == len(run.side_by_side) + 1
    header = [c.value for c in ws[1]]
    status_col = header.index("Status")
    fills = {row[status_col].value: row[0].fill.fgColor.rgb for row in ws.iter_rows(min_row=2)}
    assert fills["Match"].endswith("C6EFCE")
    assert fills["Missing in SAP"].endswith("FFC7CE")
    part_col = header.index("Part")
    assert all(isinstance(r[part_col].value, str) for r in ws.iter_rows(min_row=2))


def test_summary_sheet(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    ws = wb["Summary"]
    text = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
    assert any("NOT VALIDATED" in t and "not for management" in t for t in text)
    assert "Missing in SAP" in text and "Top findings (high severity, first 20)" in text
    assert any(t.startswith("OK:") for t in text)  # line checks shown
    counts = {}
    for row in ws.iter_rows():
        if row[0].value in ("Match", "Missing in SAP", "Qty differs") and isinstance(row[2].value, int):
            counts.setdefault(row[0].value, row[2].value)
    want = run.side_by_side["Status"].value_counts()
    assert counts == {k: int(want.get(k, 0)) for k in counts} and len(counts) == 3


def test_validated_banner(macola, sap, tmp_path):
    r = run_comparison(macola, sap, validated_by="J. 2026-12-20")
    assert r.validated and "J. 2026-12-20" in r.validation
    ws = load_workbook(write_workbook(r, tmp_path / "r.xlsx"))["Summary"]
    assert ws["A2"].value.startswith("Validated")


def test_side_by_side_sheet_indent_and_headers(run, tmp_path):
    ws = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))["Side by side"]
    assert ws["A1"].value == "MACOLA" and ws.cell(row=1, column=len(rp.SIDE_MACOLA) + 1).value == "SAP"
    assert ws.freeze_panes == "B3"
    assert ws.print_title_rows == "$1:$2"
    indents = {}
    for row in ws.iter_rows(min_row=3):
        if row[0].value:
            indents.setdefault(row[0].value, row[1].alignment.indent)
    assert indents[1] == 0 and indents[2] == 2 and indents[3] == 4
    numbers = [row[1].value for row in ws.iter_rows(min_row=3) if row[1].value]
    assert all(isinstance(v, str) for v in numbers)


def test_empty_sheets_are_valid(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    assert [c.value for c in wb["Group map"][1]] == rp.GROUP_MAP_COLUMNS
    assert "not built" in wb["Group map"]["A2"].value
    assert [c.value for c in wb["Cross-reference"][1]] == rp.CROSSREF_COLUMNS
    assert [c.value for c in wb["Overrides"][1]] == rp.OVERRIDE_COLUMNS
    assert wb["Inactive in Macola"].max_row == len(run.inactive) + 1


def test_unmatched_sheet(run):
    u = run.unmatched
    assert set(u["Only in"]) == {"Macola", "SAP"}
    assert len(u) == sum(v.startswith("Missing") for v in run.side_by_side["Status"])
    assert "700001-03" in set(u["Number as given"])


def test_unmatched_shows_layer2_suggestions(macola, sap):
    pm = pd.DataFrame([["70000106", "70000107", "Suggestion", 0.8, "Suggested", "same position, M8x16"]],
                      columns=rp.PART_MATCH_COLUMNS)
    r = run_comparison(macola, sap, part_matches=pm)
    row = r.unmatched[r.unmatched["Part"] == "70000106"].iloc[0]
    assert row["Suggested match"] == "70000107" and "M8x16" in row["Suggestion detail"]


def test_high_severity_anomaly_sorted_first():
    frame = rp.anomaly_frame([
        {"source": "SAP", "type": "Quantity 0", "part": "1", "line_id": 1, "detail": ""},
        {"source": "SAP", "type": "Empty phantom on a physical part", "severity": "High", "part": "2",
         "line_id": 2, "detail": ""},
    ])
    assert list(frame["Severity"]) == ["High", "Review"]


def test_unit_map_sheet_read_back(run, tmp_path):
    path = write_workbook(run, tmp_path / "r.xlsx")
    um = UnitMap.from_frame(pd.read_excel(path, sheet_name="Unit map", dtype=str))
    assert um.rows == UnitMap().rows


def test_unit_change_across_phantom_is_unit_mismatch(macola, sap):
    lid = int(sap.lines.loc[sap.lines["part"] == "70000121", "line_id"].iloc[0])
    r = run_comparison(macola, sap, unit_changes={("SAP", lid): "Phantom 1 KG, component 6 PC."})
    row = r.side_by_side.set_index("Part").loc["70000121"]
    assert row["Status"] == "Unit mismatch – review" and row["Severity"] == "High"
    assert row["Note"].startswith("Unit change across a phantom") and "1 KG" in row["Note"]
    assert row["Macola qty"] != "" and row["SAP qty"] != ""  # both originals kept
    assert "70000121" in set(r.discrepancies["Part"])


def test_layer2_anomalies_replace_generic_empty_phantom(macola, sap):
    extra = [{"source": "SAP", "type": "Empty phantom on a physical part", "severity": "High",
              "part": "70800200", "description": "x", "line_id": 1, "detail": "d"}]
    r = run_comparison(macola, sap, extra_anomalies=extra)
    assert "Phantom with no components" not in set(r.anomalies["Type"])
    assert r.anomalies.iloc[0]["Severity"] == "High"


def test_group_map_pairs_groups_on_side_by_side(macola, sap):
    gm = pd.DataFrame([["GRP,HSG", "70000100", "Housing", "70800100", "Same contents, different number",
                        "Review", "Phantom", "Phantom", "screw differs"]], columns=rp.GROUP_MAP_COLUMNS)
    r = run_comparison(macola, sap, group_map=gm)
    row = r.tree[r.tree["Macola number"] == "70000100"].iloc[0]
    assert row["SAP number"].lstrip("0") == "70800100"
    assert row["Status"] == "Group: Same contents, different number"
