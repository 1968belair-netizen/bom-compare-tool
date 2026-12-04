"""Synthetic family BOM with model-named groups that are NOT procurement-50 phantoms (FAKE data).

Structure copied from jacob's real finding (2026-12-04, 4PE-12-2NU-0D vs SAP 100035061): one change
added a set of "Reman Housing <model>" groups to the family BOM, items 2390-2410, with Assembly = X,
no special procurement 50 and no selection rule. Each holds a "Reman Housing R1 <model>" subgroup
with pistons, rods, a valve plate and screws. One of them names the compared model itself.

Model names (7QE-12, 7QE-14, 7RE-12), material, part and change numbers are invented.
"""

from __future__ import annotations

import datetime as dt

import cs12_boms as c

MODEL = "7QE-12-2XU-0D"  # the Macola model (synthetic)
MATERIAL = "900000500"
MATERIAL_DESC = "SYN 7QE-12-2XU-0D COMPRESSOR"
CHANGE = "500000099826"
CHANGE_DATE = dt.date(2026, 8, 1)
CHANGE_TEXT = "08/01/2026"
LATER_CHANGE, LATER_DATE = "500000099900", dt.date(2026, 9, 1)

PISTON, ROD, SCREW, MOTOR = "80001100", "80001200", "80001300", "80002000"
ROD_ASSY, CONROD = "80004000", "80004100"          # CS12 qty per parent: 2 x 1 = 2 per compressor
COVER, TERMINAL_SCREW, RANGE_VALVE = "80005100", "80006100", "80007100"
BOLT, SHIP_LABEL = "80010100", "80010200"          # inside the Macola packaging group
LABEL_M, LABEL_S = "80011000", "500070999"         # same description word for word
VALVE_PLATE, REMAN_SCREW = "80001400", "80001310"

_N_GRP = {"pur_or_mfg": "M", "stocked_fg": "N"}

# Macola: own housing group (HSG = housing via the Abbreviations sheet), motor, a valve with qty 2
MACOLA_TREE = [
    (1, "80001000", "GRP,HSG,7QE-12", "", 1, "EA", _N_GRP),
    (2, PISTON, "PISTON", "", 4, "EA", {}),
    (2, ROD, "ROD,CONNECTING", "", 4, "EA", {}),
    (2, SCREW, "SCREW,CAP", "", 8, "EA", {}),
    (1, MOTOR, "MOTOR", "", 1, "EA", {}),
    (1, "80003000", "VALVE,SERVICE", "", 2, "EA", {}),
    (1, ROD_ASSY, "ASSY,PSTN/ROD", "", 2, "EA", {"pur_or_mfg": "M"}),
    (2, CONROD, "ROD,CONNECTING", "", 1, "EA", {}),
    (1, "80005000", "GRP,CVR,7QE-12", "", 1, "EA", _N_GRP),
    (2, COVER, "COVER,HSG", "", 1, "EA", {}),
    (1, "80006000", "GRP,TERMINAL", "", 1, "EA", _N_GRP),
    (2, TERMINAL_SCREW, "SCREW,TERMINAL", "", 6, "EA", {}),
    (1, RANGE_VALVE, "VALVE,SUCTION", "", 1, "EA", {}),
    (1, "80010000", "GRP,PKG,7QE", "", 1, "EA", _N_GRP),
    (2, BOLT, "BOLT,HEX", "", 4, "EA", {}),
    (2, SHIP_LABEL, "LABEL,CAUTION", "", 1, "EA", {}),
    (1, LABEL_M, "LABEL,WARNING HOT", "", 1, "EA", {}),
]


def _reman(no, top, sub, model, *, assembly=True):
    """One 'Reman Housing <model>' group with its R1 subgroup, added by CHANGE."""
    def it(level, item_no, part, desc, qty):
        row = c.item(level, item_no, part, desc, qty=qty, chg=CHANGE, vfrom=CHANGE_DATE)
        row["assembly"] = assembly and level < 3
        return row
    return [
        it(1, no, top, f"Reman Housing {model}", 1),
        it(2, "0010", sub, f"Reman Housing R1 {model}", 1),
        it(3, "0010", PISTON, "Piston", 4),
        it(3, "0020", ROD, "Connecting rod", 4),
        it(3, "0030", VALVE_PLATE, "Valve plate", 1),
        it(3, "0040", REMAN_SCREW, "Screw", 8),
    ]


def items():
    own = [
        c.item(1, "0010", "80001000", "Housing parts 7QE-12", phantom=True),
        c.item(2, "0010", PISTON, "Piston", 4),
        c.item(2, "0020", ROD, "Connecting rod", 4),
        c.item(2, "0030", SCREW, "Screw", 8),
        c.item(1, "0020", MOTOR, "Motor"),
        c.item(1, "0030", "80003000", "Service valve", qty=3),  # a real quantity difference (3 vs 2)
        c.item(1, "0040", ROD_ASSY, "Piston rod assembly", qty=2),
        c.item(2, "0010", CONROD, "Connecting rod", qty=1),
        # model range that includes 7QE-12 (Q lies between V and N): compared normally
        c.item(1, "0050", "80005000", "Housing cover 7VC-…to 7NC-12.2", phantom=True),
        c.item(2, "0010", COVER, "Cover"),
        # 'VGA-110A' is a terminal type, not a model (models start with a digit)
        c.item(1, "0060", "80006000", "Terminal VGA-110A", phantom=True),
        c.item(2, "0010", TERMINAL_SCREW, "Screw", qty=6),
        # range whose ends have different cylinder counts: order unknown -> 'Model range – check', compared
        c.item(1, "0070", "80007000", "Suction valve 2VC..7NC-12", phantom=True),
        c.item(2, "0010", RANGE_VALVE, "Suction valve"),
        # range outside 7QE-12 (V..T does not include Q): other-model group
        # added after the original load (groups from the original load are never flagged, jacob 2026-12-04)
        c.item(1, "0080", "80008000", "Gasket set 7VE-7 TO 7TE-12", phantom=True, chg=LATER_CHANGE,
               vfrom=LATER_DATE),
        c.item(2, "0010", "80008100", "Gasket", chg=LATER_CHANGE, vfrom=LATER_DATE),
        c.item(1, "0090", LABEL_S, "label,warning  hot"),
    ]
    return (own
            + _reman("2390", "300009966", "300009808", "7QE-14")
            + _reman("2400", "300009967", "300009812", "7QE-12")   # this model, different kind: variant
            + _reman("2410", "300009968", "300009816", "7RE-12")
            # same change, same marker word REMAN, no model or a different kind: caught too
            + [c.item(1, "2420", "300009837", "Reman cylinder head 7QE-12", chg=CHANGE, vfrom=CHANGE_DATE),
               c.item(2, "0010", "80009100", "Valve plate head", chg=CHANGE, vfrom=CHANGE_DATE),
               c.item(1, "2430", "300084250", "Reman valve", chg=CHANGE, vfrom=CHANGE_DATE)])


def sap_rows(with_od=False):
    return c.rows(MATERIAL, MATERIAL_DESC, items(), with_od=with_od)
