"""SAP housing phantom named for 4XE-7 on a 4XES-7 BOM pairs with the Macola group naming the same models
(jacob 2026-12-18, Diego's 4DES-7 file). Synthetic data only."""

import side_other_model as f
from bom_compare import simple
from bom_compare.macola_loader import load_macola_frame
from bom_compare.report import run_comparison
from bom_compare.sap_loader import load_sap_rawdata


def _table(rows=None):
    m = load_macola_frame(f.macola_frame(), model=f.MODEL)
    s = load_sap_rawdata(f.sap_frame(rows), source_name=f.SAP_FILE_NAME)
    return simple.build(run_comparison(m, s), m, s)


def _row(t, mac):
    return t[t["Macola number"] == mac].iloc[0]


def test_phantom_with_contents_pairs_and_children_compare():
    t = _table()
    g = _row(t, "308099-92")
    assert g["SAP number"] == "30899283" and g["Result"] == simple.CHECK
    for n in ("300099-40", "301199-01", "304099-53"):
        assert _row(t, n)["Result"] == simple.SAME
    # the other model's housing phantom stays not used
    assert t[t["SAP number"] == "30009941"].iloc[0]["Result"] == simple.NOT_USED


def test_empty_phantom_pairs_and_says_so():
    t = _table(f.SAP_ROWS_EMPTY)
    g = _row(t, "308099-92")
    assert g["SAP number"] == "30899283" and "has no parts on this production order" in g["Reason"]
    assert _row(t, "300099-40")["Result"] == simple.DIFFERENT
