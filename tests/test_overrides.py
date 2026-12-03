import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import layer2_boms as l2  # noqa: E402
from bom_compare.matching import MATCHED, run_layer2  # noqa: E402
from bom_compare.overrides import (  # noqa: E402
    CROSSREF_COLUMNS, CROSSREF_SHEET, OVERRIDE_COLUMNS, OVERRIDES_SHEET, Overrides,
    apply_phantom_overrides, crossref_for_report, read_mapping, read_previous, write_overrides,
)


def _ov():
    ov = Overrides()
    ov.crossref = pd.DataFrame([
        {"Macola part": "700008-03", "SAP part": "70000804", "Confirmed": "Y", "Source": "Suggestion", "Note": "ok"},
        {"Macola part": "70000900", "SAP part": "70800950", "Confirmed": "", "Source": "", "Note": "check"},
    ], columns=CROSSREF_COLUMNS)
    ov.phantom = pd.DataFrame([
        {"Source": "Macola", "Part": "70000700", "Phantom": "Yes", "Note": "treat as phantom", "Compare old part": ""},
    ], columns=OVERRIDE_COLUMNS)
    return ov


def test_round_trip(tmp_path):
    path = write_overrides(tmp_path / "prev.xlsx", _ov())
    back = read_previous(path)
    assert back.problems == []
    pd.testing.assert_frame_equal(back.crossref, _ov().crossref)
    pd.testing.assert_frame_equal(back.phantom, _ov().phantom)
    assert back.confirmed_crossref() == [("700008-03", "70000804")]


def test_round_trip_through_a_report_with_other_sheets(tmp_path):
    path = tmp_path / "report.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame({"a": [1]}).to_excel(xw, sheet_name="Summary", index=False)
        for name, frame in _ov().frames().items():
            frame.to_excel(xw, sheet_name=name, index=False)
    back = read_previous(path)
    assert len(back.crossref) == 2 and len(back.phantom) == 1


def test_round_trip_changes_next_run(tmp_path):
    back = read_previous(write_overrides(tmp_path / "prev.xlsx", _ov()))
    mac = apply_phantom_overrides(l2.macola_lines(), back)
    res = run_layer2(mac, l2.sap_lines(), crossref=back)
    p = res.parts
    assert p.loc[p["Macola part"] == "70000803", "Status"].item() == MATCHED
    g = res.groups
    # override made 70000700 a phantom, so the type now agrees with SAP
    assert g.loc[g["Macola number"] == "70000700", "Status"].item() == "Match"
    assert g.loc[g["Macola number"] == "70000800", "Status"].item() == "Same contents, different number"


def test_missing_file_and_sheets_are_problems_not_crashes(tmp_path):
    ov = read_previous(tmp_path / "nope.xlsx")
    assert ov.crossref.empty and ov.problems
    path = tmp_path / "other.xlsx"
    pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    ov = read_previous(path)
    assert len(ov.problems) == 2


def test_bad_values_reported(tmp_path):
    path = tmp_path / "bad.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame([["71", "81", "maybe", "", ""], ["72", "", "Y", "", ""]],
                     columns=CROSSREF_COLUMNS).to_excel(xw, sheet_name=CROSSREF_SHEET, index=False)
        pd.DataFrame([["Oracle", "71", "Yes", "", ""], ["SAP", "81", "perhaps", "", ""]],
                     columns=OVERRIDE_COLUMNS).to_excel(xw, sheet_name=OVERRIDES_SHEET, index=False)
    ov = read_previous(path)
    assert ov.confirmed_crossref() == []
    assert ov.phantom.empty
    assert len(ov.problems) == 4


def test_loose_headers(tmp_path):
    path = tmp_path / "loose.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame({" macola  PART": ["71"], "sap part": ["81"], "CONFIRMED": ["yes"]}).to_excel(
            xw, sheet_name="cross-reference", index=False)
    ov = read_previous(path)
    assert ov.confirmed_crossref() == [("71", "81")]


def test_phantom_override_sap_leading_zeros():
    ov = Overrides()
    ov.phantom = pd.DataFrame([{"Source": "SAP", "Part": "000070000110", "Phantom": "No", "Note": ""}])
    sap = apply_phantom_overrides(l2.sap_lines(), ov)
    assert "User override: phantom no" in sap.loc[sap["part"] == "70000110", "phantom_evidence"].item()


def test_crossref_for_report_adds_suggestions_unconfirmed():
    res = run_layer2(l2.macola_lines(), l2.sap_lines())
    rows = crossref_for_report(Overrides(), res.parts)
    r = rows[rows["Macola part"] == "70000803"].iloc[0]
    assert (r["SAP part"], r["Confirmed"]) == ("70000804", "")
    # existing typed rows win and are not duplicated
    rows2 = crossref_for_report(_ov(), res.parts)
    assert (rows2["Macola part"].isin(["70000803", "700008-03"])).sum() == 1


def test_read_mapping(tmp_path):
    p = tmp_path / "map.csv"
    pd.DataFrame({"Legacy item": ["700001-01", ""], "SAP Material": ["000070000101", "x"]}).to_csv(p, index=False)
    frame, problems = read_mapping(p)
    assert frame.values.tolist() == [["700001-01", "000070000101"]] and problems == []
    p2 = tmp_path / "map2.xlsx"
    pd.DataFrame({"A": ["71"], "B": ["81"]}).to_excel(p2, index=False)
    frame, problems = read_mapping(p2)
    assert frame.values.tolist() == [["71", "81"]] and problems


def test_empty_crossref_is_fine(tmp_path):
    assert Overrides().confirmed_crossref() == []
    ov = Overrides()
    ov.crossref = pd.DataFrame(columns=CROSSREF_COLUMNS)
    write_overrides(tmp_path / "empty.xlsx", ov)
    back = read_previous(tmp_path / "empty.xlsx")
    assert back.confirmed_crossref() == [] and back.problems == []
    res = run_layer2(l2.macola_lines(), l2.sap_lines(), crossref=back)
    assert not res.parts.empty


def test_compare_old_part_row(tmp_path):
    """Overrides 'Compare old part' = Y with Phantom blank is kept (findings.py compares the old part)."""
    path = tmp_path / "c.xlsx"
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        pd.DataFrame([["Macola", "70000161", "", "compare anyway", "Y"]],
                     columns=OVERRIDE_COLUMNS).to_excel(xw, sheet_name=OVERRIDES_SHEET, index=False)
    ov = read_previous(path)
    assert not [p for p in ov.problems if "Overrides" in p] and list(ov.phantom["Compare old part"]) == ["Y"]
