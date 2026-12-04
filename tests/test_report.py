import pandas as pd
import pytest
from openpyxl import load_workbook

import synthetic_boms as syn
from bom_compare import report as rp
from bom_compare import sheets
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
    assert l1.loc["70000195", "Status"] == "SAP uses a part obsolete in Macola"


# ---------------------------------------------------------------- workbook

H = sheets.HEADER_ROW


def test_workbook_sheets_and_layout(run, tmp_path):
    path = write_workbook(run, tmp_path / "out" / "report.xlsx")
    wb = load_workbook(path)
    # no SAP file here, so no RawHeader to copy
    assert wb.sheetnames == [n for n in rp.SHEET_ORDER if n != rp.SAP_HEADER_RAW]
    assert wb.sheetnames[0] == "Summary"
    for ws in wb.worksheets:
        assert ws.page_setup.fitToWidth == 1
        assert ws.sheet_properties.pageSetUpPr.fitToPage
        if ws.title not in ("Summary", "Run info"):
            assert ws.page_setup.orientation == "landscape"
            assert ws.freeze_panes in (f"A{H + 1}", f"B{H + 2}")
    ws = wb["Parts compared"]
    assert ws.auto_filter.ref.startswith(f"A{H}:")
    assert ws.max_row == len(run.side_by_side) + H
    header = [c.value for c in ws[H]]
    status_col = header.index("Status")
    fills = {row[status_col].value: row[0].fill.fgColor.rgb for row in ws.iter_rows(min_row=H + 1)}
    assert fills["Match"].endswith(rp.GREEN)
    assert fills["Missing in SAP"].endswith(rp.RED)
    assert fills["Converted match"].endswith(rp.ORANGE)
    part_col = header.index("Part number (matching key)")
    assert all(isinstance(r[part_col].value, str) for r in ws.iter_rows(min_row=H + 1))


def test_title_band_description_and_plain_headers(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    for ws in wb.worksheets:
        if ws.title in rp.raw_sheets.RAW_TITLES:
            continue  # raw source tabs are plain: notes, then the input's own header row
        assert ws["A1"].value == ws.title.upper()  # capitals for the sheet title only
        assert ws["A1"].font.name == "Tahoma" and ws["A1"].font.b
        assert ws["A2"].value and not ws["A2"].value.isupper()  # one-line description
    ws = wb["Parts compared"]
    labels = [c.value for c in ws[H]]
    assert "Qty per compressor – Macola" in labels and "Part number – SAP" in labels
    for c in ws[H]:
        assert c.font.name == "Tahoma" and c.font.b and c.font.sz >= 11
        assert c.alignment.wrap_text and c.fill.fgColor.rgb.endswith(rp.HEADER_FILL)
        assert not c.value.isupper() or len(c.value) <= 4  # normal case (SAP is an abbreviation)
    sizes = {c.font.sz for row in ws.iter_rows(min_row=H + 1) for c in row if c.value is not None}
    names = {c.font.name for row in ws.iter_rows(min_row=H + 1) for c in row if c.value is not None}
    assert min(sizes) >= 10 and names == {"Tahoma"}


def test_logo_on_every_sheet(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    assert all(len(ws._images) == (0 if ws.title in rp.raw_sheets.RAW_TITLES else 1) for ws in wb.worksheets)


def test_report_reads_back_by_label(run, tmp_path):
    """Every table sheet reads back with the internal column names it was written with."""
    path = write_workbook(run, tmp_path / "r.xlsx")
    written = {
        "Side by side": run.tree, "Parts compared": run.side_by_side, "Discrepancies": run.discrepancies,
        "Unmatched parts": run.unmatched, "Anomalies": run.anomalies, "Inactive in Macola": run.inactive,
        "All lines": run.all_lines, "Cross-reference": run.crossref, "Overrides": run.overrides,
        "Unit map": run.unit_map.to_frame(),
    }
    for name, frame in written.items():
        back = sheets.read_report_sheet(path, name)
        assert list(back.columns) == list(frame.columns), name
        assert len(back) == len(frame), name


def test_labels_unique_per_sheet():
    own = {"Side by side": rp.SIDE_COLUMNS, "Parts compared": rp.LAYER1_COLUMNS, "Discrepancies": rp.LAYER1_COLUMNS,
           "All lines": rp.ALL_LINES_COLUMNS, "Inactive in Macola": rp.INACTIVE_COLUMNS,
           "Unmatched parts": rp.UNMATCHED_COLUMNS, "Anomalies": rp.ANOMALY_SHEET_COLUMNS,
           "Group map": rp.GROUP_MAP_COLUMNS}
    for sheet, cols in own.items():
        labels = [sheets.label(sheet, c) for c in cols]
        assert len(set(labels)) == len(labels), sheet
        assert [sheets.internal(sheet, lab) for lab in labels] == list(cols), sheet


def test_colour_always_has_a_text_status(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    for name in ("Parts compared", "Discrepancies", "Side by side"):
        ws = wb[name]
        start = H + 2 if name == "Side by side" else H + 1
        header = [c.value for c in ws[start - 1]]
        st = header.index("Status")
        for row in ws.iter_rows(min_row=start):
            if row[0].fill.fgColor.rgb[-6:] in (rp.RED, rp.ORANGE, rp.GREEN):
                assert row[st].value


def test_summary_sheet(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    ws = wb["Summary"]
    text = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
    assert any("Not validated" in t and "not for management" in t for t in text)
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
    assert ws[f"A{H}"].value.startswith("Validated")


def test_side_by_side_sheet_indent_and_headers(run, tmp_path):
    ws = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))["Side by side"]
    assert ws[f"A{H}"].value == "Macola" and ws.cell(row=H, column=len(rp.SIDE_MACOLA) + 1).value == "SAP"
    assert ws.freeze_panes == f"B{H + 2}"
    assert ws.print_title_rows == f"${H}:${H + 1}"
    indents = {}
    for row in ws.iter_rows(min_row=H + 2):
        if row[0].value:
            indents.setdefault(row[0].value, row[1].alignment.indent)
    assert indents[1] == 0 and indents[2] == 2 and indents[3] == 4
    numbers = [row[1].value for row in ws.iter_rows(min_row=H + 2) if row[1].value]
    assert all(isinstance(v, str) for v in numbers)


def test_empty_sheets_are_valid(run, tmp_path):
    path = write_workbook(run, tmp_path / "r.xlsx")
    wb = load_workbook(path)
    assert list(sheets.read_report_sheet(path, "Group map").columns) == rp.GROUP_MAP_COLUMNS
    assert "did not run" in wb["Group map"]["A2"].value
    assert [c.value for c in wb["Cross-reference"][H]] == rp.CROSSREF_COLUMNS
    assert [c.value for c in wb["Overrides"][H]] == rp.OVERRIDE_COLUMNS
    assert wb["Inactive in Macola"].max_row == len(run.inactive) + H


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
    assert row["Suggested match"] == "000000000070000107" and "M8x16" in row["Suggestion detail"]  # as given


def test_high_severity_anomaly_sorted_first():
    frame = rp.anomaly_frame([
        {"source": "SAP", "type": "Quantity 0", "part": "1", "line_id": 1, "detail": ""},
        {"source": "SAP", "type": "Empty phantom on a physical part", "severity": "High", "part": "2",
         "line_id": 2, "detail": ""},
    ])
    assert list(frame["Severity"]) == ["High", "Review"]


def test_unit_map_sheet_read_back(run, tmp_path):
    path = write_workbook(run, tmp_path / "r.xlsx")
    um = UnitMap.from_frame(sheets.read_report_sheet(path, "Unit map", as_text=True))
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


# --- Main findings (laptop rerun after PR #30, 2026-12-03) ------------------------------

def _findings_run(macola, sap, anomalies=(), rows=()):
    r = run_comparison(macola, sap)
    extra = rp.anomaly_frame(list(anomalies))
    r.anomalies = pd.concat([r.anomalies, extra], ignore_index=True)
    return {label: (sev, n, ex) for label, sev, n, ex in rp.main_findings(r)}, r


def test_main_findings_each_empty_phantom_in_one_theme(macola, sap):
    from bom_compare import groups as G
    found, _ = _findings_run(macola, sap, [
        {"source": "SAP", "type": G.EMPTY_PHYSICAL, "severity": "High", "part": "30807159", "line_id": 1},
        {"source": "SAP", "type": G.EMPTY_OTHER, "part": "30807159", "line_id": 2},
        {"source": "SAP", "type": G.EMPTY_ASSEMBLY, "part": "30809143", "line_id": 3},
        {"source": "SAP", "type": rp.order_issues.OTHER_MODEL_MATCH, "part": "30807236",
         "description": "Housing 4HTEU-20L", "line_id": 4},
    ])
    own = found["This model's own phantoms empty in SAP"]
    assert own[1] == 1 and own[2] == "30809143"  # not 30807159, and no other-model housings here
    shares = found["   Shares its parts: other-model housings holding this model's group contents"]
    assert shares[1] == 1 and "30807236 (Housing 4HTEU-20L)" in shares[2]
    physical = found["Empty phantoms on physical parts"]
    assert physical[1] == 1 and physical[2].startswith("30807159")  # count = the anomaly list


def test_main_findings_unit_problems_counted_once(macola, sap):
    from bom_compare import groups as G
    found, r = _findings_run(macola, sap, [
        {"source": "SAP", "type": G.UNIT_CHANGE, "severity": "High", "part": "70000150", "line_id": 1}])
    label = "Unit problems (units that can't be converted, unit change across a phantom)"
    assert found[label][1] == 1 and found[label][2] == "70000150"  # mismatch row + unit change: one part
    labels = [x[0] for x in rp.main_findings(r)]
    assert labels.index(label) == labels.index([x for x in labels if x.startswith("Packaging")][0]) + 5


def test_main_findings_pair_note_counts_only_its_own_theme(macola, sap):
    # laptop rerun 2026-12-03: note said "9 of them" under 8 physical phantoms; a piston phantom
    # (not physical) paired with a Macola part was counted there too
    from bom_compare import groups as G
    _, r = _findings_run(macola, sap, [
        {"source": "SAP", "type": G.EMPTY_PHYSICAL, "severity": "High", "part": "30807159", "line_id": 1},
        {"source": "SAP", "type": G.EMPTY_OTHER, "part": "30809143", "line_id": 2},
    ])
    extra = pd.DataFrame([
        {"Part": "70000001", "Macola number": "70000001", "SAP number": "000000000030807159",
         "Status": rp.findings.EMPTY_PAIR, "Category": ""},
        {"Part": "302700-43", "Macola number": "302700-43", "SAP number": "30809143",
         "Status": rp.findings.EMPTY_PAIR, "Category": ""},
    ])
    r.side_by_side = pd.concat([r.side_by_side, extra], ignore_index=True)
    found = {label: (n, ex) for label, _sev, n, ex in rp.main_findings(r)}
    assert "1 of these 1 paired" in found["Empty phantoms on physical parts"][1]
    assert "1 of these 1 paired" in found["This model's own phantoms empty in SAP"][1]
