import pandas as pd
from openpyxl import load_workbook

from bom_compare import order_issues as oi
from bom_compare import report as rp
from bom_compare.report import run_comparison, write_workbook


def test_model_keys():
    assert [k[:2] for k in oi.model_keys("Housing 4JTEU-15L")] == [("4JTE", "15")]
    assert [k[:2] for k in oi.model_keys("4HTE-15K,230/3/60,BSE85K OIL")] == [("4HTE", "15")]
    assert oi.model_keys("SCREW,M8X16-10.9") == []  # not a model name
    assert oi.model_keys("Housing 4HTE, D34") == []  # no size: never flagged
    assert ("4HTE", "15") in oi.own_models("4HTE-15-2NU-0K")


def _lines(rows):
    cols = ["line_id", "part", "description", "is_phantom", "parent_line_id", "path"]
    return pd.DataFrame([dict(zip(cols, r)) for r in rows])


def test_find_other_model_phantoms_takes_whole_subtree():
    lines = _lines([
        (1, "30809143", "Housing 4HTE-15 D34", True, None, "30809143"),
        (2, "30807236", "Housing 4HTEU-20L", True, None, "30807236"),
        (3, "30227430", "Piston", False, 2, "30807236 > 30227430"),
        (4, "30800001", "Rivet set", True, 2, "30807236 > 30800001"),
        (5, "30800002", "Rivet", False, 4, "30807236 > 30800001 > 30800002"),
        (6, "30809999", "Nameplate group", True, None, "30809999"),
    ])
    found = oi.find_other_model_phantoms(lines, oi.own_models("4HTE-15-2NU-0K"))
    assert len(found) == 1
    p = found[0]
    assert p.line_id == 2 and p.model == "4HTEU-20" and p.line_ids == {2, 3, 4, 5}
    a = oi.anomalies(found, lines)[0]
    assert a["severity"] == "High" and a["type"] == oi.OTHER_MODEL and "4 line(s)" in a["detail"]


def test_no_own_model_means_nothing_flagged():
    lines = _lines([(1, "1", "Housing 4JTEU-15L", True, None, "1")])
    assert oi.find_other_model_phantoms(lines, set()) == []


def test_report_groups_other_model_phantoms(run, sap):
    assert sorted(p.part for p in run.other_model) == ["70800300", "70800310"]
    other_ids = oi.other_model_line_ids(run.other_model)
    assert run.other_model_line_count == 4
    # not compared, not in Discrepancies
    assert not {"70000301", "70000311", "70800300", "70800310"} & set(run.side_by_side["Part"])
    assert not {"70000301", "70000311"} & set(run.discrepancies["Part"])
    # one High finding per phantom
    found = run.anomalies[run.anomalies["Type"] == oi.OTHER_MODEL]
    assert sorted(found["Part"]) == ["70800300", "70800310"] and set(found["Severity"]) == {"High"}
    # still on All lines (tagged) and Side by side
    tagged = run.all_lines[run.all_lines["Role"].str.startswith(oi.OTHER_MODEL)]
    assert sorted(tagged["Line"]) == sorted(other_ids)
    on_tree = run.tree[run.tree["Status"] == oi.OTHER_MODEL]
    assert sorted(int(x) for x in on_tree["SAP line"]) == sorted(other_ids)
    assert dict(run.run_info)["Lines moved out of Discrepancies"].startswith("4 SAP line(s)")


def test_summary_and_discrepancies_sheet_show_counts(run, tmp_path):
    wb = load_workbook(write_workbook(run, tmp_path / "r.xlsx"))
    cells = {str(c.value) for row in wb["Summary"].iter_rows() for c in row if c.value is not None}
    assert "Real differences (high-severity parts)" in cells
    assert "Other-model phantom lines (order issue)" in cells
    assert any(c.startswith("TST-200") for c in cells)
    disc = [str(c.value) for row in wb["Discrepancies"].iter_rows() for c in row if c.value]
    assert any("moved to 'Anomalies'" in c for c in disc)


def test_without_other_models_nothing_changes(macola, sap):
    r = run_comparison(macola, sap, other_model=[])
    assert "70000301" in set(r.side_by_side["Part"]) and not r.other_model
