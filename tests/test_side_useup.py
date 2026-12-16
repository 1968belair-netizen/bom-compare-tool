"""'Use up stock' number change (jacob 2026-12-16): Macola still carries an old group number whose description
says RPLCD BY <new>, <new> is inactive in Macola, and SAP already uses <new> as one purchased part. Green, and
the machining / raw-casting lines under the old number are green too. FAKE numbers, synthetic data only."""

import pandas as pd
import pytest

import synthetic_boms as syn
from bom_compare import simple
from bom_compare.macola_loader import load_macola_frame
from bom_compare.report import run_comparison
from bom_compare.sap_loader import load_sap_rawdata

MODEL = "SIM-18-5PU"
_M = {"pur_or_mfg": "M"}
_G = {"pur_or_mfg": "M", "prod_cat": "099"}
_OFF = {"activity_fg": "I"}
MACOLA_TREE = [
    (1, "790700-01", "PLT,VALVE", "", 1, "EA", {}),
    (1, "315215-01", "ASSY,HSG CVR,SIM-13.2", "", 1, "EA", _G),
    (2, "315220-01", "USE UP STCK,RPLCD BY 315220-11 HSG,CVR,END,MACH", "", 1, "EA", _G),
    (3, "315220-01-X", "HSG,CVR,END,MACH LBR", "", 1, "EA", {}),
    (3, "515220-10", "HSG,CVR,RPLCS 51522-00 END,RAW CSTG", "", 1, "EA", {}),
    (1, "315220-11", "HSG,CVR,END,MACH", "", 1, "EA", _OFF),   # inactive in Macola
    (1, "515220-00", "HSG,CVR,END,RAW CSTG", "", 1, "EA", _OFF),  # inactive in Macola
    # same shape but the new number is NOT used by SAP: must stay a gap
    (1, "315300-01", "USE UP STCK,RPLCD BY 315300-11 PLATE", "", 1, "EA", _G),
    (2, "315300-01-X", "PLATE,MACH LBR", "", 1, "EA", {}),
]
SAP_ROWS = [
    ("79070001", "Valve plate", "1", "PC", ""),
    ("31522011", "Housing cover", "1", "PC", ""),
]


@pytest.fixture(scope="module")
def table():
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=MACOLA_TREE), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(SAP_ROWS)],
                                      columns=cols), source_name="BOM_6010_100099918_20261216.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def _row(t, macola="", sap=""):
    if macola:
        t = t[t["Macola number"] == macola]
    if sap:
        t = t[t["SAP number"] == sap]
    assert len(t) == 1, (macola, sap)
    return t.iloc[0]


def test_use_up_stock_number_change_is_green(table):
    print(table[["Macola number", "SAP number", "Result", "Reason"]].to_string())
    r = _row(table, "315220-01", "31522011")
    assert r["Result"] == simple.EXPLAINED
    assert ("Number change: Macola still uses the old number 315220-01 (use up stock); SAP already uses "
            "315220-11. SAP is correct; Macola is out of date. Acceptable.") in r["Reason"]
    assert _row(table, sap="31522011")["Macola number"] == "315220-01"


def test_machining_and_raw_lines_under_it_are_green(table):
    for n in ("315220-01-X", "515220-10"):
        r = _row(table, n)
        assert r["Result"] == simple.EXPLAINED and simple.MACHINING_RAW_TAG in r["Reason"], n


def test_inactive_new_and_raw_numbers_unaffected(table):
    for n in ("315220-11", "515220-00"):
        assert _row(table, n)["Result"] == simple.NOT_USED


def test_without_a_sap_part_on_the_new_number_nothing_turns_green(table):
    assert _row(table, "315300-01-X")["Result"] == simple.DIFFERENT
    assert _row(table, "315300-01")["Result"] != simple.EXPLAINED


# ---------------------------------------------------------------- SAP-only line placed under its own parent

def _line(lid, parent, level, num):
    return pd.Series({"line_id": lid, "parent_line_id": parent, "level": level, "part_original": num,
                      "has_children": 0, "description": "x"})


def test_sap_only_line_is_moved_under_its_own_parent_group():
    # real case (jacob 2026-12-16): SAP-only 'pipe cap' (parent: shut-off valve group B) was displayed in the
    # middle of shaft seal group A because of its SAP line order
    a, b = _line(1, None, 1, "A"), _line(2, None, 1, "B")
    a_kid, b_kid = _line(3, 1, 2, "AK"), _line(4, 2, 2, "BK")
    cap = _line(9, 2, 2, "CAP")
    rows = [simple.Row(m=a, s=_line(11, None, 1, "A")), simple.Row(s=cap),
            simple.Row(m=a_kid, s=_line(13, 11, 2, "AK")),
            simple.Row(m=b, s=_line(12, None, 1, "B")), simple.Row(m=b_kid, s=_line(14, 12, 2, "BK"))]
    rows[1].s = _line(19, 12, 2, "CAP")  # SAP parent = B (line 12)
    out = simple._rule_place_sap_only(rows)
    names = [simple._given(r.line) for r in out]
    assert names == ["A", "AK", "B", "BK", "CAP"]
    # a line already inside its parent's block stays where it is
    assert simple._rule_place_sap_only(list(out)) == out
