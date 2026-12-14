"""Synthetic BOM pair for the simple Side by side rules (jacob 2026-12-14).

FAKE part numbers (79xxxxxx / 59xxxxxx / 39xxxxxx) and invented descriptions. The patterns mirror
what jacob saw on a real production-order BOM vs Macola, no real data:

1. obsolete parts: Macola 'OBS-REPLACED BY' / 'REPLACES' descriptions name the SAP number
2. motor: SAP keeps the motor under a motor phantom, Macola has one MTR line
3. paint: Macola has one 50 GA DRUM part, SAP splits paint into Top Coat / hardener / primer phantoms
4. packaging renumbered in SAP with a near-identical description
5. one part in several places (Macola total 7, SAP total 3)
6. purchased finished parts that Macola lists with machining labour (-X) and raw casting (5xxxxx) child
   lines while SAP lists the finished part as one part; plus negatives that must stay Check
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
    (1, "796265-61", "MTR,CPLT,10HP,230-460/60", "", 1, "EA", {}),                 # 2b: motor on both BOMs
    (1, "995-0001-03", "BAG,POLY,HEATSEAL,4X6,2MIL", "", 1, "EA", {}),             # 4: packaging
    (1, "308019-90", "GRP,VLV,SUCT", "", 1, "EA", _GRP),                           # 5: gasket in 3 places
    (2, "792704-11", "GSKT,FLAT", "", 2, "EA", {}),
    (1, "308001-01", "GRP,VLV,DISCH", "", 1, "EA", _GRP),
    (2, "792704-11", "GSKT,FLAT", "", 1, "EA", {}),
    (1, "792831-04", "KIT,GSKT", "", 2, "EA", {"pur_or_mfg": "M"}),
    (2, "792704-11", "GSKT,FLAT", "", 2, "EA", {}),
    (2, "792704-05", "GSKT,SUCT,STRNR", "", 2, "EA", {}),
    # 2c: kit gasket that replaces an old number the SAP kit still uses (Macola total 5)
    (1, "792832-04", "KIT,GSKT,VLV", "", 2, "EA", {"pur_or_mfg": "M"}),
    (2, "792705-11", "GSKT,FLAT REPLACES 792705-01", "", 2, "EA", {}),
    # 4b: real-looking packaging descriptions with vendor noise, in two places (total 3)
    (2, "995-0001-13", "BAG,POLY,HEATSEAL,4x6,2MIL, S-947 / ** 1 box = 1000 ** VMI", "", 1, "EA", {}),
    (1, "804191-18", "KIT,INSTR,COMPS", "", 1, "EA", {"pur_or_mfg": "M"}),
    (2, "995-0001-13", "BAG,POLY,HEATSEAL,4x6,2MIL, S-947 / ** 1 box = 1000 ** VMI", "", 1, "EA", {}),
    (2, "995-0001-09", "BAG,POLY,ZIPLOCK,5x7,4MIL #S-3120 **1 box = 1,000**VMI", "", 1, "EA", {}),
    (2, "995-0001-02", "BAG,POLY,HEATSEAL,3x5,2MIL,VM S-943,1000/PK", "", 1, "EA", {}),  # no SAP 3x5 bag
    (1, "792705-11", "GSKT,FLAT REPLACES 792705-01", "", 1, "EA", {}),
    # 6: machining labour / raw casting under a purchased finished part (SAP: one part)
    (1, "395235-01", "HSG,CVR,SIM..12", "", 1, "EA", {"pur_or_mfg": "M"}),
    (2, "395235-01-X", "HSG,CVR,SIM-12,MACH LBR", "", 1, "EA", {}),
    (2, "595235-00", "HSG,CVR,SIM.12,RAW CSTG", "", 1, "EA", {}),
    (2, "797001-01", "SCR,HEX,M8", "", 4, "EA", {}),                       # negative: normal part
    (2, "597002-00", "SPACER,RAW FINISH", "", 1, "EA", {}),                # negative: RAW, other number
    (2, "397003-01-X", "SPACER,MACH LBR", "", 1, "EA", {}),                # negative: -X of another part
    (1, "392371-25", "HEAD,CYL,SIM,AIR,MFLR NEW ECOLINE", "", 2, "EA", {"pur_or_mfg": "M"}),
    (2, "592371-50", "HEAD,CYL,SIM,AIR,RAW CSTG NEW ECOLINE", "", 1, "EA", {}),
    (2, "392371-25-X", "HEAD,CYL,SIM,AIR,MFLR,MACH LB NEW ECOLINE", "", 1, "EA", {}),
    (1, "391115-01", "SHFT,ECC,SIM,PUMP", "", 1, "EA", {"pur_or_mfg": "M"}),
    (2, "391115-01-X", "SHFT,ECC,SIM,MACH LBR", "", 1, "EA", {}),
    (2, "591115-00", "SHFT,ECC,RAW,SIM,PUMP", "", 1, "EA", {}),
    (2, "391115-01-Y", "SHFT,ECC,SIM,HEAT TREAT", "", 1, "EA", {}),      # negative: no MACH, not -X
]

# (material, description, qty, unit, phantom): rows in sequence, a phantom owns the rows after it.
SAP_ROWS = [
    ("79000101", "Valve plate", "1", "PC", ""),
    ("79000201", "Gasket flat", "1", "PC", ""),
    ("79000305", "Screw hex", "2", "PC", ""),
    ("59000691", "BAG,POLY,HEATSEAL,4x6,2MIL", "1", "PC", ""),
    ("59000700", "Sticker Germany warning", "1", "PC", ""),
    ("79270511", "Gasket flat", "1", "PC", ""),
    ("39800396", "Motor SIM-12 SPKZ", "1", "PC", "X"),
    ("39800397", "Motor 10,0 HP-PW, SPKZ 61", "1", "PC", "X"),
    ("59070639", "LBL,TORQUE,TERM,M8 10 Nm MAX", "1", "PC", ""),
    ("79626561", "Built-in motor-K", "1", "PC", ""),
    ("39809344", "Top Coat", "1", "PC", "X"),
    ("59000696", "PNT,GRN,BITZER,DTM,50 GA DRUM", "0.328", "KG", ""),
    ("39809346", "Hardener top coat", "1", "PC", "X"),
    ("59000697", "Hardener green", "0.04", "KG", ""),
    ("39809349", "ALEXIT-hardener 455", "0.037", "KG", "X"),  # empty paint phantoms
    ("39809350", "SEEVENAX-primer 113-66", "0.394", "KG", "X"),
    ("39809347", "Primer", "1", "PC", "X"),
    ("59000698", "Primer grey", "0.1", "KG", ""),
    ("39809348", "Hardener primer", "1", "PC", "X"),
    ("59000699", "Hardener grey", "0.01", "KG", ""),
    ("79283104", "Kit gasket", "2", "PC", "X"),
    ("79270405", "Gasket suction strainer", "4", "PC", ""),
    ("30801990", "Suction valve", "1", "PC", "X"),
    ("79270411", "Gasket flat", "2", "PC", ""),
    ("30800101", "Discharge valve", "1", "PC", "X"),
    ("79270411", "Gasket flat", "1", "PC", ""),
    ("79283204", "Gasket set valve", "2", "PC", "X"),
    ("79270501", "Gasket flange other", "4", "PC", ""),
    ("59000991", "BAG,POLY,HEATSEAL,4x6,2MIL,", "2", "PC", ""),
    ("80419118", "Acc. kit op. instruction", "1", "PC", "X"),
    ("59000991", "BAG,POLY,HEATSEAL,4x6,2MIL,", "1", "PC", ""),
    ("59000993", "BAG,POLY,ZIPLOCK,5x7,4MIL", "1", "PC", ""),
    ("39523501", "Housing cover SIM-12", "1", "PC", ""),
    ("39237125", "Cylind. head air, SIM", "2", "PC", ""),
    ("39111501", "Eccent.shaft, pump lubric.", "1", "PC", ""),
]


def macola_frame() -> pd.DataFrame:
    return syn.macola_query_result(model=MODEL, tree=MACOLA_TREE)


def sap_frame() -> pd.DataFrame:
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    return pd.DataFrame([[f"{(i + 1) * 10:04d}", m, d, q, u, "L", p] for i, (m, d, q, u, p) in enumerate(SAP_ROWS)],
                        columns=cols)
