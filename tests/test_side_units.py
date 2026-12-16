"""Incompatible units never end as Match in Side by side (KG vs GAL with the same number). Synthetic data only."""

import pandas as pd

import synthetic_boms as syn
from bom_compare import simple
from bom_compare.macola_loader import load_macola_frame
from bom_compare.report import run_comparison
from bom_compare.sap_loader import load_sap_rawdata

MODEL = "SIM-U-2NU"


def _table(macola_unit, sap_unit, qty="2"):
    tree = [(1, "391000-01", "GRP,SIM", "", 1, "EA", {"pur_or_mfg": "M", "prod_cat": "099"}),
            (2, "700123-01", "FLUID,TEST", "", float(qty), macola_unit, {})]
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    sap = pd.DataFrame([["0010", "39100001", "Group SIM", "1", "PC", "L", "X"],
                        ["0020", "70012301", "Fluid test", qty, sap_unit, "L", ""]], columns=cols)
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=tree), model=MODEL)
    s = load_sap_rawdata(sap, source_name="BOM_6010_100099915_20261216.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def _row(t):
    return t[t["Macola number"] == "700123-01"].iloc[0]


def test_kg_vs_gal_same_number_is_not_a_match():
    r = _row(_table("KG", "GAL"))
    assert r["Result"] == simple.DIFFERENT
    assert "No allowed conversion between GAL and KG." in r["Reason"]


def test_same_units_same_number_still_match():
    assert _row(_table("EA", "PC"))["Result"] == simple.SAME


# ---------------------------------------------------------------- 2026-12-16: unit map defaults, rows 28 / 35

def test_ga_vs_gal_is_a_plain_match_without_a_conversion_note():
    r = _row(_table("GA", "GAL"))
    assert r["Result"] == simple.SAME and "Converted" not in r["Reason"]


def test_litres_are_not_converted_by_default(monkeypatch):
    from bom_compare import units
    monkeypatch.setattr(units, "DEFAULT_UNIT_MAP_ROWS",
                        [r for r in units.DEFAULT_UNIT_MAP_ROWS if r[4] != "test only"])
    r = _row(_table("GA", "L"))
    assert r["Result"] == simple.DIFFERENT and "No allowed conversion between L and GA." in r["Reason"]


def test_sap_only_empty_phantom_is_red_and_names_the_phantom():
    tree = [(1, "700123-01", "PART,TEST", "", 1, "EA", {})]
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    sap = pd.DataFrame([["0010", "70012301", "Part test", "1", "PC", "L", ""],
                        ["0020", "70099901", "Empty group", "1", "PC", "L", "X"]], columns=cols)
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=tree), model=MODEL)
    s = load_sap_rawdata(sap, source_name="BOM_6010_100099915_20261216.xlsx")
    t = simple.build(run_comparison(m, s), m, s)
    r = t[t["SAP number"] == "70099901"].iloc[0]
    assert r["Result"] == simple.DIFFERENT
    assert "SAP phantom 70099901 has no parts under it in the export, so SAP issues nothing for it." in r["Reason"]


def test_sap_uses_obsolete_part_is_orange_with_the_shared_lead():
    m = load_macola_frame(syn.macola_query_result(), model=syn.MACOLA_MODEL)
    s = load_sap_rawdata(syn.sap_rawdata(), source_name=syn.SAP_FILE_NAME)
    t = simple.build(run_comparison(m, s), m, s)
    hits = t[t["Reason"].str.contains("SAP uses a part that Macola has marked obsolete")]
    assert len(hits) and (hits["Result"] == simple.CHECK).all()
    assert hits["Reason"].str.contains(r"^(?:.*)Obsolete number: SAP uses a part", regex=True).all()
