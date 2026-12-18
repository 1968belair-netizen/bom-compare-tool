"""Synthetic BOM pair: SAP housing phantom named for a model that differs from the BOM's own model only by a
letter (4XES-7 vs 4XE-7), while Macola's group on this BOM names the same models. FAKE numbers (2026-12-18)."""

from __future__ import annotations

import pandas as pd

import synthetic_boms as syn

MODEL = "4XES-7-4SU-1Y"
SAP_FILE_NAME = "BOM_6010_100099918_20261218.xlsx"
_GRP = {"pur_or_mfg": "M", "prod_cat": "099"}

MACOLA_TREE = [
    (1, "308099-92", "GRP,HSG,CE3,4XE-5/4XE-7", "", 1, "EA", _GRP),
    (2, "300099-40", "HSG,4-CYL,D50,", "", 1, "EA", {}),
    (2, "301199-01", "SHFT,ECC,4-CYL", "", 1, "EA", {}),
    (2, "304099-53", "PLT,VLV,D50", "", 2, "EA", {}),
    (1, "370099-01", "GSKT,COVER", "", 1, "EA", {}),
]

# (material, description, qty, unit, phantom): rows in sequence, a phantom owns the rows after it.
SAP_ROWS = [
    ("30899283", "Housing 4XE-5 / 4XE-7 (w. crII)", "1", "PC", "X"),
    ("30009940", "Housing 4-cyl D50", "1", "PC", ""),
    ("30119901", "Eccentric shaft 4-cyl", "1", "PC", ""),
    ("30409953", "Valve plate D50", "2", "PC", ""),
    ("37009901", "Gasket cover", "1", "PC", ""),
    ("30899284", "Housing 4XE-9 / 4XE-11", "1", "PC", "X"),
    ("30009941", "Housing 6-cyl D50", "1", "PC", ""),
]
# Diego's real case: the phantom has no parts at all on the production order
SAP_ROWS_EMPTY = [("30899283", "Housing 4XE-5 / 4XE-7 (w. crII)", "1", "PC", "X"), ("37009901", "Gasket cover", "1", "PC", "")]


def macola_frame() -> pd.DataFrame:
    return syn.macola_query_result(model=MODEL, tree=MACOLA_TREE)


def sap_frame(rows=None) -> pd.DataFrame:
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    return pd.DataFrame([[f"{(i + 1) * 10:04d}", m, d, q, u, "L", p] for i, (m, d, q, u, p) in enumerate(rows or SAP_ROWS)],
                        columns=cols)
