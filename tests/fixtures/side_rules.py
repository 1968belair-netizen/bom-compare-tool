"""Synthetic BOM pair for the simple Side by side rules (jacob 2026-12-14).

FAKE part numbers (79xxxxxx / 59xxxxxx / 39xxxxxx) and invented descriptions. The patterns mirror
what jacob saw on a real production-order BOM vs Macola, no real data:

1. obsolete parts: Macola 'OBS-REPLACED BY' / 'REPLACES' descriptions name the SAP number
2. motor: SAP keeps the motor under a motor phantom, Macola has one MTR line
3. paint: Macola has one 50 GA DRUM part, SAP splits paint into Top Coat / hardener / primer phantoms
4. packaging renumbered in SAP with a near-identical description
5. one part in several places (Macola total 7, SAP total 3)
"""

from __future__ import annotations

import pandas as pd

import synthetic_boms as syn

MODEL = "SIM-12-2NU"
SAP_FILE_NAME = "BOM_6010_100099912_20261214.xlsx"
_GRP = {"pur_or_mfg": "M", "prod_cat": "099"}

MACOLA_TREE = [
    (1, "790001-01", "PLT,VALVE", "", 1, "EA", {}),                                # plain match
    (1, "790002-02", "GSKT,FLAT REPLACES 790002-01", "", 1, "EA", {}),             # 1: SAP still on -01
    (1, "790003-01", "OBS-REPLACED BY 790003-05", "SCR,HEX", 2, "EA", {}),         # 1: SAP has -05
    (1, "790010-01", "MTR,CPLT,460V", "", 1, "EA", {}),                            # 2: motor
    (1, "099-9999-84", "GRP,PNT,C4", "", 1, "EA", _GRP),                           # 3: paint group
    (2, "791254-55", "PNT,GRN,BITZER,DTM,50 GA DRUM", "", 0.085, "GA", {}),
    (1, "995-0001-03", "BAG,POLY,HEATSEAL,4X6,2MIL", "", 1, "EA", {}),             # 4: packaging
    (1, "308019-90", "GRP,VLV,SUCT", "", 1, "EA", _GRP),                           # 5: gasket in 3 places
    (2, "792704-11", "GSKT,FLAT", "", 2, "EA", {}),
    (1, "308001-01", "GRP,VLV,DISCH", "", 1, "EA", _GRP),
    (2, "792704-11", "GSKT,FLAT", "", 1, "EA", {}),
    (1, "792831-04", "KIT,GSKT", "", 2, "EA", {"pur_or_mfg": "M"}),
    (2, "792704-11", "GSKT,FLAT", "", 2, "EA", {}),
]

# (material, description, qty, unit, phantom): rows in sequence, a phantom owns the rows after it.
SAP_ROWS = [
    ("79000101", "Valve plate", "1", "PC", ""),
    ("79000201", "Gasket flat", "1", "PC", ""),
    ("79000305", "Screw hex", "2", "PC", ""),
    ("59000691", "BAG,POLY,HEATSEAL,4x6,2MIL", "1", "PC", ""),
    ("59000700", "Sticker Germany warning", "1", "PC", ""),
    ("79283104", "Kit gasket", "2", "PC", ""),
    ("39800396", "Motor SIM-12 SPKZ", "1", "PC", "X"),
    ("39809344", "Top Coat", "1", "PC", "X"),
    ("59000696", "PNT,GRN,BITZER,DTM,50 GA DRUM", "0.328", "KG", ""),
    ("39809346", "Hardener top coat", "1", "PC", "X"),
    ("59000697", "Hardener green", "0.04", "KG", ""),
    ("39809347", "Primer", "1", "PC", "X"),
    ("59000698", "Primer grey", "0.1", "KG", ""),
    ("39809348", "Hardener primer", "1", "PC", "X"),
    ("59000699", "Hardener grey", "0.01", "KG", ""),
    ("30801990", "Suction valve", "1", "PC", "X"),
    ("79270411", "Gasket flat", "2", "PC", ""),
    ("30800101", "Discharge valve", "1", "PC", "X"),
    ("79270411", "Gasket flat", "1", "PC", ""),
]


def macola_frame() -> pd.DataFrame:
    return syn.macola_query_result(model=MODEL, tree=MACOLA_TREE)


def sap_frame() -> pd.DataFrame:
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    return pd.DataFrame([[f"{(i + 1) * 10:04d}", m, d, q, u, "L", p] for i, (m, d, q, u, p) in enumerate(SAP_ROWS)],
                        columns=cols)
