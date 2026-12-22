"""0.9.14 Side by side clarifications (jacob 2026-12-14) on a synthetic pair. Synthetic data only."""

import pytest
from openpyxl.utils import get_column_letter
from openpyxl import load_workbook

import side_rows_v14 as f
from bom_compare import simple
from bom_compare.macola_loader import load_macola_frame
from bom_compare.report import run_comparison
from bom_compare.sap_loader import load_sap_rawdata


@pytest.fixture(scope="module")
def table():
    m = load_macola_frame(f.macola_frame(), model=f.MODEL)
    s = load_sap_rawdata(f.sap_frame(), source_name=f.SAP_FILE_NAME)
    return simple.build(run_comparison(m, s), m, s)


def _row(table, macola="", sap=""):
    t = table
    if macola:
        t = t[t["Macola number"] == macola]
    if sap:
        t = t[t["SAP number"] == sap]
    assert len(t) == 1, (macola, sap, len(t))
    return t.iloc[0]


def test_1_identical_label_description_is_proposed_as_one_part(table):
    r = _row(table, "996-0001-01", "500070639")
    assert r["Result"] == simple.CHECK
    assert r["Reason"].startswith("Proposed match, confirm: identical descriptions (Macola 996-0001-01, SAP 500070639).")


def test_2_placeholder_and_obsolete_lines_are_explained(table):
    r = _row(table, "099-0000-00")
    assert r["SAP number"] == "" and r["Result"] == simple.EXPLAINED
    assert r["Reason"] == simple.PLACEHOLDER_REASON and r["Reason"].endswith("Acceptable.")
    # 2026-12-22: "OBS..." in the description is green only when the line is inactive in Macola (inactive lines
    # are never compared). This one is active, so Macola still pulls it: stays a difference, with the reason.
    r = _row(table, "778066-02")
    assert r["SAP number"] == "" and r["Result"] != simple.EXPLAINED
    assert simple.OBSOLETE_ACTIVE_NOTE in r["Reason"]
    # an obsolete line that names its replacement is not just obsolete: the new number is missing in SAP
    # row 29 (jacob 2026-12-16): orange Check, one sentence, shared lead with row 28
    r = _row(table, "778067-01")
    assert r["Result"] == simple.CHECK
    assert r["Reason"] == ("Obsolete number: Macola still uses 778067-01, but its description says it was replaced "
                           "by 778067-02; SAP has neither number. Confirm which part to use.")


def test_3_reman_lines_grouped_at_the_end_under_one_check_row(table):
    head = table[table["SAP description"] == "Reman option groups (4)"]
    assert len(head) == 1 and head.iloc[0]["Result"] == simple.CHECK
    assert "waiting for the selection rules (dependencies) to be changed on the master BOM" in head.iloc[0]["Reason"]
    i = head.index[0]
    below = table.loc[i + 1:]
    assert list(below["SAP number"]) == ["300004966", "300004967", "300004837", "300084250"]
    assert (below["Result"] == simple.CHECK).all() and (below["Reason"] == simple.REMAN_LINE).all()
    assert not table.loc[:i - 1, "SAP description"].astype(str).str.startswith("Reman").any()


def test_4_every_row_shows_its_parent_on_each_bom(table):
    for _, r in table.iterrows():
        if r["Macola number"]:
            assert r["Macola parent"], r["Macola number"]
        if r["SAP number"]:
            assert r["SAP parent"], r["SAP number"]
    assert _row(table, "996-0001-01")["Macola parent"] == "391000-01 GRP,HSG,SIM"
    assert _row(table, "996-0001-01")["SAP parent"] == "39100001 Housing SIM"
    assert _row(table, "391000-01")["Macola parent"] == simple.TOP_LEVEL


def test_4_groups_with_identical_descriptions_pair_and_their_parts_sit_below(table):
    g = _row(table, "099-0021-02", "300004887")
    assert g["Result"] == simple.CHECK and "Groups paired by description" in g["Reason"]
    i = table.index[table["Macola number"] == "099-0021-02"][0]
    kids = table.loc[i + 1:i + 2]
    assert list(kids["Macola number"]) == ["995-0001-02", "963-7000-03"]
    for _, k in kids.iterrows():
        assert k["Result"] == simple.CHECK and k["Reason"] == simple.DESC_ONLY_WHY.format(mac="099-0021-02", sap="300004887")
        assert "SAP 0" not in k["Reason"] and "In Macola only" not in k["Reason"]
        assert k["Macola parent"].startswith("099-0021-02")


def test_5_quantity_difference_says_both_quantities_and_ratio(table):
    assert _row(table, "761802-03")["Reason"].startswith("Macola 2, SAP 1 (Macola is 2x).")
    assert _row(table, "780104-05")["Reason"].startswith("Macola 6, SAP 3 (Macola is 2x).")
    assert _row(table, "778103-15")["Reason"].startswith("Macola 1, SAP 2 (SAP is 2x).")


def test_5_same_factor_on_every_line_is_noted_on_the_group(table):
    g = _row(table, "308000-57")
    assert g["Result"] == simple.GROUP
    assert "All lines in this group differ by the same factor (Macola 2x SAP)" in g["Reason"]
    assert "second phantom that should be selected on the variant" in g["Reason"]
    assert "same factor" not in _row(table, "308019-81")["Reason"]  # only one line differs there


def test_every_line_once_and_reman_rows_fold_in_the_workbook(table, tmp_path):
    m = load_macola_frame(f.macola_frame(), model=f.MODEL)
    s = load_sap_rawdata(f.sap_frame(), source_name=f.SAP_FILE_NAME)
    simple.check(table, m.lines, s.lines)
    wb = load_workbook(simple.write_workbook(table, tmp_path / "v14.xlsx", model=f.MODEL))
    ws = wb[simple.SHEET]
    head = [c.value for c in ws[2]]
    assert head[simple.NM - 1] == "Macola parent" and head[2 * simple.NM - 1] == "SAP parent"
    assert ws.column_dimensions["F"].hidden  # Macola parent: present but hidden by default
    assert not ws.column_dimensions[get_column_letter(2 * simple.NM)].hidden  # SAP parent visible
    folded = [r for r in range(3, ws.max_row + 1) if ws.row_dimensions[r].outline_level == 1]
    assert len(folded) == 4
    summ = {r[0]: r[1] for r in wb[simple.SUMMARY].iter_rows(values_only=True) if r[0]}
    assert summ["Check: Reman option lines"] == 4
