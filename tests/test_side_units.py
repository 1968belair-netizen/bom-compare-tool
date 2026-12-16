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
