"""Part types, abbreviations, specs and obsolete-by-description notes (jacob, 2026-12-03).

Every trap in the notes column of part_types_seed.csv has a case below (comment = seed row).
"""

import pandas as pd
import pytest

from bom_compare import parttypes as P

V = P.default()

TRAPS = [
    # Screw (fastener): 'Sealing screw' is a Plug; 'Cyl.-head w. screws' is a Cylinder head
    ("Hexagon screw M8x16", "Screw (fastener)"),
    ("SCR,HHC,M8X16", "Screw (fastener)"),
    ("Sealing screw", "Plug / sealing screw"),
    ("Cyl.-head w. screws", "Cylinder head"),
    # Plug / sealing screw: SAP 'Sealing screw M24x1,5' closes a port
    ("Sealing screw M24x1,5", "Plug / sealing screw"),
    # Washer: anything with DIN 7603 is a Sealing ring
    ("WSHR,CU,10X16X1,DIN 7603", "Sealing ring"),
    ("WSHR,LOCK,M8", "Washer"),
    # Sealing ring: spec override, DIN 7603 anywhere
    ("Sealing ring DIN 7603", "Sealing ring"),
    ("Washer DIN7603 A10x16x2", "Sealing ring"),
    # Ring (other): 'Oil splasher ring' is a ring, not oil
    ("Oil splasher ring", "Ring (other)"),
    # Gasket: Dutch 'Pakking aansluitplaat'
    ("Pakking aansluitplaat", "Gasket"),
    ("KIT,GSKT", "Gasket"),
    # Pressure relief valve: kept apart from Valve
    ("VLV,PRV", "Pressure relief valve"),
    ("Pressure relief valve", "Pressure relief valve"),
    ("Check valve", "Valve"),
    ("VLV,CHK", "Valve"),
    # Valve plate: 'Valve plate' is a plate, 'Gasket valve plate' is a Gasket
    ("Valve plate", "Valve plate"),
    ("PLT,VLV", "Valve plate"),
    ("Gasket valve plate", "Gasket"),
    # Plate (other): terminal plate
    ("Terminal plate", "Plate (other)"),
    ("PLT,TERM", "Plate (other)"),
    # Insulator: PLT,INSUL vs 'Insulating foil'
    ("PLT,INSUL", "Insulator"),
    ("Insulating foil", "Insulator"),
    # Housing: 'Housing cover' is a Cover; 'Housing parts' is a group
    ("HSG", "Housing"),
    ("Housing cover", "Cover"),
    ("Housing parts", "Group (skip for suggestions)"),
    # Cover: 'BRNG,CVR' = bearing cover (cover, not bearing)
    ("BRNG,CVR", "Cover"),
    ("BRNG", "Bearing / bushing"),
    # Piston: 'Piston compl. w. con. rod' includes the rod
    ("Piston compl. w. con. rod", "Piston"),
    # Connecting rod: only when not part of 'Piston compl.'
    ("Connecting rod", "Connecting rod"),
    ("ROD,CONN", "Connecting rod"),
    # Cylinder head: not 'Head cap screw' / 'Ch.head screw'
    ("Cylinder head", "Cylinder head"),
    ("Head cap screw M8x25", "Screw (fastener)"),
    ("Ch.head screw", "Screw (fastener)"),
    # Strainer / filter: 'Gasket suction strainer' is a Gasket
    ("STRNR,SUCT", "Strainer / filter"),
    ("Suction gas filter", "Strainer / filter"),
    ("Gasket suction strainer", "Gasket"),
    # Motor: 'Motor fixing' is a mounting group
    ("Motor fixing", "Group (skip for suggestions)"),
    ("GRP,MTR FXG", "Group (skip for suggestions)"),
    ("Built-in motor", "Motor"),
    # Heater: 'plug for heater' is a Plug
    ("plug for heater", "Plug / sealing screw"),
    ("HTR,CRNKCSE", "Heater"),
    # Motor protection module: INT = Kriwan / SE-B
    ("INT,SE-B3115", "Motor protection module"),
    # Terminal / lug: 'Terminal plate' is a Plate; 'Electr.terminal box' is a Terminal box
    ("TERM,STRIP", "Terminal / lug"),
    ("Electr.terminal box", "Terminal box"),
    # Terminal box: Macola BOX is a terminal box only when followed by TERM; otherwise Packaging
    ("BOX,TERM", "Terminal box"),
    ("BOX,SHIPPING", "Packaging"),
    ("BOX", "Packaging"),
    # Label / nameplate: SAP 'Bonding sheet' = Macola LBL
    ("Bonding sheet", "Label / nameplate"),
    ("LBL", "Label / nameplate"),
    ("Name plate", "Label / nameplate"),
    # Oil: not 'Oil splasher ring' and not 'LBL,OIL'
    ("OIL,POE85K", "Oil"),
    ("LBL,OIL", "Label / nameplate"),
    # Paint
    ("PNT,GRN,DTM", "Paint / coating"),
    ("Bitz.gr. top coat", "Paint / coating"),
    # Group: GRP alone; KIT uses the second word
    ("GRP,HSG,4HTE-15", "Group (skip for suggestions)"),
    # SAP's US-created items are written Macola style (upper case, commas): read noun-first
    ("VLV,SCHR,1/4 NPTF", "Valve"),
    # obsolete prefixes and purchasing notes are stripped before reading the type
    ("OBS-REPLACED BY 343517-80 SCR,HHC,M8X20", "Screw (fastener)"),
    ("REPLACED BY 910011-50-2K PNT,GRN,DTM", "Paint / coating"),
    ("GSKT,VLV VMI", "Gasket"),
    ("LBL,WARNING ORDER ROLLS ONLY", "Label / nameplate"),
]


@pytest.mark.parametrize("description, expected", TRAPS)
def test_part_type_traps(description, expected):
    assert V.part_type(description) == expected


def test_groups_are_marked_for_skipping():
    assert V.is_group("Group (skip for suggestions)") and not V.is_group("Gasket")


def test_specs():
    assert P.specs("Sealing screw M24x1,5") == {"thread": {"M24X1.5"}}
    assert P.specs("VLV,SCHR,3/8-24 UNF")["thread"] == {"3/8-24 UNF"}
    assert P.specs("PLUG,1/8 NPTF")["thread"] == {"1/8 NPTF"}
    assert P.specs("Sealing ring DIN 7603 A10x16x2") == {"standard": {"DIN 7603"}, "size": {"A10X16X2"}}
    assert P.specs("Housing 4HTE-15 D34")["bore"] == {"D34"}
    assert P.specs("Cyl.-head 2xcrII")["CRII"] == {"2xCRII"}
    assert P.specs("MTR,7.5 HP")["HP"] == {"7.5 HP"}
    a, b = P.specs("PSTN,D34"), P.specs("Piston D38")
    assert P.spec_conflicts(a, b) == ["bore D34 vs D38"] and P.shared_specs(a, b) == []


def test_obsolete_notes():
    n = P.obsolete_note("REPLACED BY 910011-50-2K PNT,GRN,DTM")
    assert n.obsolete and n.replaced_by == ["910011-50-2K"]
    assert P.obsolete_note("OBS-REPLACED BY 343517-80 SCR").replaced_by == ["343517-80"]
    assert P.obsolete_note("RPLCD BY 30111860").replaced_by == ["30111860"]
    assert P.obsolete_note("OBS- USE 30111860").replaced_by == ["30111860"]
    assert P.obsolete_note("OBS,SCRAP").obsolete and not P.obsolete_note("OBS,SCRAP").replaced_by
    # "REPLACES" / "RPLCS": this part replaces an older one; a link, not obsolete
    for text in ("REPLACES 30111860 SHFT,ECC", "SHFT,ECC RPLCS 30111860"):
        n = P.obsolete_note(text)
        assert not n.obsolete and n.replaces == ["30111860"]
    assert P.replacement_keys("910011-50-2K") == ["910011502K", "91001150"]


def test_abbreviations_written_out():
    assert V.expand("STRNR,SUCT") == "strainer suction"
    assert "screw" in V.expand("SCR,HHC")
    assert V.expand("Suction gas filter") == "suction gas filter"


def test_unknown_words_counted():
    words = V.unknown_words(["BRACKET,MTG", "Bracket", "GSKT,VLV"])
    assert words.most_common(1) == [("BRACKET", 2)] and "GSKT" not in words


def test_edited_sheets_are_used():
    seed = P.seed_frames()
    pt = pd.concat([seed[P.PART_TYPES], pd.DataFrame([{"part_type": "Bracket", "macola_patterns": "BRKT",
                                                         "sap_patterns": "bracket", "notes": ""}])])
    v = P.from_frames(pt, seed[P.ABBREVIATIONS])
    assert v.part_type("BRKT,MTG") == "Bracket" and v.part_type("Bracket") == "Bracket"
    assert V.part_type("BRKT,MTG") == ""
