"""Synthetic BOM pair for the 0.9.14 Side by side clarifications (jacob 2026-12-14).

FAKE part numbers and invented descriptions; the patterns mirror jacob's 4PE-12 run, no real data:

1. a label on both BOMs under different numbers with the identical description
2. Macola placeholder (EMPTY PHANTOM / NO SELECTION) and an OBSOLETE line with no SAP counterpart
3. SAP-only 'Reman ...' option groups at the top of the SAP list
4. a Macola packaging group and a SAP group with the identical description (SAP lists it as one part)
5. a sight-glass group where every line is 2x in Macola, and a label group with one quantity difference
"""

from __future__ import annotations

import pandas as pd

import synthetic_boms as syn

MODEL = "SIM-14-2NU"
SAP_FILE_NAME = "BOM_6010_100099914_20261214.xlsx"
_GRP = {"pur_or_mfg": "M", "prod_cat": "099"}

MACOLA_TREE = [
    (1, "391000-01", "GRP,HSG,SIM", "", 1, "EA", _GRP),
    (2, "792000-01", "HSG,SIM", "", 1, "EA", {}),
    (2, "996-0001-01", "LBL,TORQUE,TERM,C4/B5/B6,M8 10 Nm MAX", "", 1, "EA", {}),      # 1
    (1, "099-0000-00", "GRP,NO SELECTION, EMPTY PHANTOM FOR BOM USAGE", "", 1, "EA", _GRP),  # 2
    (1, "778066-02", 'OBSOLETE LBL,BITZER,"NEW ECOLINE"', "", 1, "EA", {}),              # 2
    (1, "778067-01", "OBS-REPLACED BY 778067-02 LBL,SIM", "", 1, "EA", {}),             # 2 negative
    (1, "792831-04", "KIT,GSKT,VLV", "", 2, "EA", {"pur_or_mfg": "M"}),
    (2, "792704-05", "GSKT,SUCT", "", 2, "EA", {}),
    (2, "099-0021-02", 'GRP,PCKG,BAGS,POLY,3" X 5"', "", 1, "EA", _GRP),                # 4
    (3, "995-0001-02", "BAG,POLY,HEATSEAL,3x5,2MIL,VM S-943,1000/PK", "", 1, "EA", {}),
    (3, "963-7000-03", "LBL,DIRECTTHERMAL,2.25 X .7 1 ROLL = 1780 LBLS", "", 1, "EA", {}),
    (1, "308000-57", "GRP,SGHT GLS,SIM", "", 1, "EA", _GRP),                            # 5
    (2, "761802-03", "SGHT GLS,COMP,SIM", "", 2, "EA", {}),
    (2, "772003-39", "O-RING,SGHT GLS,SIM", "", 2, "EA", {}),
    (2, "780104-05", "SCR,HHC,M6X18", "", 6, "EA", {}),
    (1, "308019-81", "GRP,LBL,NO OIL,SIM", "", 1, "EA", _GRP),                          # 5 negative
    (2, "778103-15", "LBL, BLANK OIL LVL", "", 1, "EA", {}),
    (2, "778200-10", "TAG,TIE-ON,NO OIL CHARGE", "", 1, "EA", {}),
]

# (material, description, qty, unit, phantom): rows in sequence, a phantom owns the rows after it.
SAP_ROWS = [
    ("300004966", "Reman Housing SIM-14", "1", "PC", ""),
    ("300004967", "Reman Housing SIM-20", "1", "PC", ""),
    ("300004837", "Reman Heads Cyl,SIM,AIR", "1", "PC", ""),
    ("300084250", "Reman Valve Compl. D28L", "1", "PC", ""),
    ("39100001", "Housing SIM", "1", "PC", "X"),
    ("79200001", "Housing", "1", "PC", ""),
    ("500070639", "LBL,TORQUE,TERM,C4/B5/B6,M8 10 Nm MAX", "1", "PC", ""),
    ("79283104", "Gasket set", "2", "PC", "X"),
    ("79270405", "Gasket suction", "4", "PC", ""),
    ("300004887", 'GRP,PCKG,BAGS,POLY,3" X 5"', "2", "PC", ""),
    ("30800057", "Sight glass group", "1", "PC", "X"),
    ("76180203", "Sight glass", "1", "PC", ""),
    ("77200339", "O-ring sight glass", "1", "PC", ""),
    ("78010405", "Hexagon screw M6x18", "3", "PC", ""),
    ("30801981", "No bonding sheet oil", "1", "PC", "X"),
    ("77810315", "Bonding sheet oil level", "2", "PC", ""),
    ("77820010", "Tie-on tag no oil", "1", "PC", ""),
]


def macola_frame() -> pd.DataFrame:
    return syn.macola_query_result(model=MODEL, tree=MACOLA_TREE)


def sap_frame() -> pd.DataFrame:
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    return pd.DataFrame([[f"{(i + 1) * 10:04d}", m, d, q, u, "L", p] for i, (m, d, q, u, p) in enumerate(SAP_ROWS)],
                        columns=cols)
