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


# ---------------------------------------------------------------- bad pairing and quantity 0 (jacob 2026-12-16)

def _full(lid, num, desc, **kw):
    d = {"line_id": lid, "parent_line_id": None, "level": 1, "part_original": num, "description": desc,
         "has_children": 0, "is_phantom": False, "qty_extended": 1.0, "unit": "EA"}
    d.update(kw)
    return pd.Series(d)


def test_cable_is_never_one_row_with_a_paint_phantom():
    from bom_compare import parttypes
    vocab = parttypes.from_frames(None, None)
    cable = _full(1, "344006-04", "CBL,GND,240/M6/M8 16mm2", has_children=1)
    paint = _full(2, "30809346", "ALEXIT-hardener 455", is_phantom=True, unit="KG")
    rows = simple._rule_split_incompatible([simple.Row(m=cable, s=paint, result=simple.GROUP)], vocab, [])
    assert [(r.m is not None, r.s is not None) for r in rows] == [(True, False), (False, True)]
    # same part type, different numbers: left alone (other rules decide)
    other = _full(3, "344006-05", "CBL,GND,240/M6/M8 6mm2")
    keep = simple._rule_split_incompatible([simple.Row(m=cable, s=other)], vocab, [])
    assert len(keep) == 1


def test_macola_quantity_zero_is_not_used_and_not_in_totals(table):
    r = _row(table, "315220-01-X")  # unaffected by the rule: quantity 1
    assert r["Result"] == simple.EXPLAINED
    rows = [simple.Row(m=_full(5, "344006-03", "CBL,GND,6mm2", qty_extended=0.0), result=simple.DIFFERENT,
                       reason="x")]
    out = simple._rule_zero_qty(rows)
    assert out[0].result == simple.NOT_USED and "quantity is 0" in out[0].reason


# ---------------------------------------------------------------- inactive replacement chain (jacob 2026-12-16)

def _washer_table(sap_qty="2"):
    tree = [
        (1, "318054-08", "GRP,C/PTS,SIM", "", 1, "EA", _G),
        (2, "382201-03", "WSHR,SPRG,A6,DIN 127 RPLCD BY 382150-01", "", 2, "EA", _OFF),
        (2, "382150-01", "WSHR,S,LOCK,6,FST REPLACES 382201-03", "", 2, "EA", _OFF),
        (2, "790800-01", "SCR,HEX", "", 1, "EA", {}),
    ]
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=tree), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    rows = [("31805408", "Housing parts", "1", "PC", "X"), ("38215001", "Lock washer S 6 FST", sap_qty, "PC", ""),
            ("79080001", "Screw", "1", "PC", "")]
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(rows)],
                                      columns=cols), source_name="BOM_6010_100099918_20261216.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def test_sap_on_new_number_while_macola_chain_is_inactive_is_green():
    t = _washer_table()
    r = _row(t, sap="38215001")
    assert r["Result"] == simple.EXPLAINED and "replaces 382201-03" in r["Reason"] and "SAP is correct" in r["Reason"]
    for n in ("382201-03", "382150-01"):
        assert _row(t, n)["Result"] == simple.NOT_USED


def test_inactive_replacement_with_different_quantity_stays_check():
    assert _row(_washer_table("5"), sap="38215001")["Result"] != simple.EXPLAINED


# ---------------------------------------------------------------- module wrapped by its own SAP phantom (jacob 2026-12-16)

def _module_table():
    tree = [
        (1, "343502-60", "GRP,BOX,TERM,SIM", "", 1, "EA", _G),
        (2, "347035-03", "INT,SE-B5,110/240V", "", 1, "EA", _M),
        (3, "347035-01", "INT,SE-B3,OLD", "", 0, "EA", {}),
        (1, "790900-01", "SCR,HEX", "", 1, "EA", {}),
    ]
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=tree), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    rows = [("34350260", "Terminal box", "1", "PC", "X"), ("34703503", "Control module SE-B5 110-240V", "1", "PC", ""),
            ("30809416", "Control module SE-B5 110-240V", "1", "PC", "X"),
            ("34703503", "Control module SE-B5 110-240V", "1", "PC", ""),
            ("79090001", "Screw", "1", "PC", "")]
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(rows)],
                                      columns=cols), source_name="BOM_6010_100099918_20261216.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def test_module_in_own_phantom_and_in_box_phantom_green_box_copy_check():
    t = _module_table()
    own = t[(t["SAP number"] == "34703503") & (t["Macola number"] == "")]
    assert len(own) == 1
    r = own.iloc[0]
    assert r["Result"] == simple.EXPLAINED and "own phantom 30809416" in r["Reason"] and "counts as the module" in r["Reason"]
    box = t[t["Macola number"] == "347035-03"].iloc[0]
    assert box["Result"] == simple.CHECK
    assert "remove it from 34350260 on the master BOM" in box["Reason"] and "30809416" in box["Reason"]


# ---------------------------------------------------------------- SAP on the replacement; new number not in Macola

def _gasket_table(sap_qty="1", sap_parent_ok=True):
    tree = [
        (1, "318007-18", "GRP,PLT,BTM,SIM", "", 1, "EA", _G),
        (2, "372415-01", "USE UP STCK,RPLCD BY 372415-03 GSKT,BTM PLT", "", 1, "EA", _OFF),
        (2, "372415-02", "OBS-REPLACED BY 372415-03 GSKT,BTM PLT,MTL", "", 1, "EA", _OFF),
        (2, "362003-01", "STRNR,OIL", "", 1, "EA", {}),
        (1, "318008-18", "GRP,OTHER", "", 1, "EA", _G),
        (2, "362004-01", "SPRG", "", 1, "EA", {}),
    ]
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=tree), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    rows = [("31800718", "Bottom plate", "1", "PC", "X"), ("36200301", "Oil filter", "1", "PC", ""),
            ("37241503", "Flat gasket K|5+6", sap_qty, "PC", ""),
            ("31800818", "Other", "1", "PC", "X"), ("36200401", "Spring", "1", "PC", "")]
    if not sap_parent_ok:  # the gasket sits under the other group instead
        rows = [rows[0], rows[1], rows[3], rows[4], rows[2]]
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(rows)],
                                      columns=cols), source_name="BOM_6010_100099918_20261218.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def test_sap_on_replacement_of_two_inactive_macola_lines_is_green():
    r = _row(_gasket_table(), sap="37241503")
    assert r["Result"] == simple.EXPLAINED
    assert "372415-01 and 372415-02 are replaced by 372415-03" in r["Reason"] and "SAP is correct" in r["Reason"]


def test_replacement_stays_orange_when_quantity_or_parent_differs():
    assert _row(_gasket_table("5"), sap="37241503")["Result"] != simple.EXPLAINED
    assert _row(_gasket_table(sap_parent_ok=False), sap="37241503")["Result"] != simple.EXPLAINED


# ---------------------------------------------------------------- oil: same grade, different part numbers (jacob 2026-12-18)

def _oil_table(sap_qty="4.5", two_sap=False):
    tree = [(1, "793-5101-55", "OIL,SOLEST 31HE,55GAL,BSE32, 55GAL DRUM", "", 1.06, "GA", {}),
            (1, "790900-01", "SCR,HEX", "", 1, "EA", {})]
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=tree), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    rows = [("91511025", "Refrigerator oil BSE 32 Tank", sap_qty, "L", ""), ("79090001", "Screw", "1", "PC", "")]
    if two_sap:
        rows.insert(1, ("91511026", "Refrigerator oil BSE 32 Drum", "1", "L", ""))
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(rows)],
                                      columns=cols), source_name="BOM_6010_100099918_20261218.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def test_oils_pair_on_grade_and_show_both_quantities():
    r = _row(_oil_table(), "793-5101-55", "91511025")
    assert r["Result"] == simple.EXPLAINED and "Same oil (BSE32)" in r["Reason"]
    assert "Macola 1.06 GA; SAP 4.5 L" in r["Reason"] and "4.01 L" in r["Reason"]


def test_oil_far_apart_is_check_and_several_candidates_are_not_paired():
    assert _row(_oil_table("9"), "793-5101-55", "91511025")["Result"] == simple.CHECK
    t = _oil_table(two_sap=True)
    assert (t[t["Macola number"] == "793-5101-55"]["SAP number"] == "").all()
    assert "Possible oil match" in _row(t, "793-5101-55")["Reason"]
