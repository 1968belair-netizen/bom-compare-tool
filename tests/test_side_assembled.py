"""Rule 11 (jacob 2026-12-16, reverses PR 56): a SAP production-order BOM breaks down only phantoms; an
assembly is issued to production as ONE part. Macola lines inside an assembly that SAP lists as one
(non-phantom) part are light green Explained with a note saying why.

Mirrors the real 6GE-34 finding (Macola 302238-40 piston/rod assembly, SAP 30223840 one part) and the
real shut-off valve group (308000-87 / 30800087, gaskets 372301-03 and 372303-02 also inside kit
372822-05) with FAKE numbers (79xxxx) and invented descriptions. Synthetic data only.
"""

import pandas as pd
import pytest
from openpyxl import load_workbook


import synthetic_boms as syn
from bom_compare import simple
from bom_compare.macola_loader import load_macola_frame
from bom_compare.report import run_comparison
from bom_compare.sap_loader import load_sap_rawdata

MODEL = "SIM-34-2NU"
_M = {"pur_or_mfg": "M"}
MACOLA_TREE = [
    (1, "790600-01", "PLT,VLV", "", 1, "EA", {}),                                   # plain match
    (1, "793238-40", "ASSY,PSTN/ROD,SIM,NEW ECOLINE", "", 6, "EA", _M),             # SAP: one real part
    (2, "793233-96", "PSTN,CPLT,SIM", "", 1, "EA", {}),
    (2, "782141-01", "WSHR,SPRG,CON", "", 2, "EA", {}),
    (2, "793115-10", "ASSY,ROD,CONN", "", 1, "EA", {}),
    (1, "790500-01", "SCR,HEX,M10", "", 8, "EA", {}),                               # not in the assembly
    (1, "793430-06", "KIT,ELEC,CONN,SIM", "", 1, "EA", _M),                         # SAP: empty phantom
    (2, "793431-01", "CONN,RING", "", 4, "EA", {}),
    (2, "793432-01", "LUG,TERM", "", 3, "EA", {}),
]
# (material, description, qty, unit, phantom); a phantom owns the rows after it, so the empty one is last
SAP_ROWS = [
    ("79060001", "Valve plate", "1", "PC", ""),
    ("79323840", "Piston compl. w. conn. rod", "6", "PC", ""),
    ("79070001", "Extra SAP-only part", "2", "PC", ""),
    ("79343006", "Kit elec conn", "1", "PC", "X"),
]


@pytest.fixture(scope="module")
def table():
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=MACOLA_TREE), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(SAP_ROWS)],
                                      columns=cols), source_name="BOM_6010_100099934_20261214.xlsx")
    return simple.build(run_comparison(m, s), m, s)


def _row(t, macola="", sap=""):
    if macola:
        t = t[t["Macola number"] == macola]
    if sap:
        t = t[t["SAP number"] == sap]
    assert len(t) == 1, (macola, sap)
    return t.iloc[0]


@pytest.mark.parametrize("child", ["793233-96", "782141-01", "793115-10"])
def test_children_of_non_phantom_assembly_are_explained(table, child):
    row = _row(table, child)
    assert row["SAP number"] == "" and row["Result"] == simple.EXPLAINED
    assert row["Reason"] == ("Part of assembly 793238-40 (SAP 79323840). SAP issues this assembly to production "
                             "as one finished part (it is not a phantom), so its parts are not listed separately "
                             "on the SAP production BOM. Only phantoms are broken down into their parts. "
                             "Acceptable.")
    assert "total Macola" not in row["Reason"]  # left out of the per-part totals


def test_assembly_row_itself_is_still_compared(table):
    row = _row(table, "793238-40", "79323840")
    assert row["Result"] == simple.GROUP and row["Reason"] == simple.ASSEMBLY_HEADER


@pytest.mark.parametrize("child", ["793431-01", "793432-01"])
def test_contents_of_empty_phantom_are_red_with_the_shared_wording(table, child):
    # row 23 (jacob 2026-12-16): same colour and wording as a SAP-only empty phantom (row 35)
    row = _row(table, child)
    assert row["Result"] == simple.DIFFERENT
    assert row["Reason"] == simple.EMPTY_PHANTOM_WHY.format(mac="793430-06", sap="79343006", part=child)
    assert row["Reason"].startswith("SAP phantom 79343006 has no parts under it in the export, so SAP issues nothing for it.")
    assert f"Affected Macola part: {child}" in row["Reason"]


def test_lines_outside_the_assembly_are_unaffected(table):
    assert _row(table, "790500-01")["Result"] == simple.DIFFERENT
    assert _row(table, sap="79070001")["Result"] == simple.DIFFERENT
    assert _row(table, "790600-01", "79060001")["Result"] == simple.SAME


def test_delivered_assembled_needs_a_non_phantom_part_paired_by_number():
    s = pd.Series({"has_children": False, "is_phantom": False, "part": "79323840", "part_raw": "79323840"})
    m = pd.Series({"part": "793238-40", "part_raw": "793238-40"})
    assert simple._delivered_assembled(simple.Row(m=m, s=s, result=simple.GROUP))
    phantom = pd.Series({**s, "is_phantom": True})
    assert not simple._delivered_assembled(simple.Row(m=m, s=phantom, result=simple.GROUP))
    assert not simple._delivered_assembled(simple.Row(m=m, s=pd.Series({**s, "has_children": True})))
    other = pd.Series({"part": "099-0021-02", "part_raw": "099-0021-02"})  # paired by description only
    assert not simple._delivered_assembled(simple.Row(m=other, s=s, result=simple.CHECK))


def test_summary_counts_assembly_parts_and_explains_words(table, tmp_path):
    assert simple.assembled_count(table) == 3
    ws = load_workbook(simple.write_workbook(table, tmp_path / "a.xlsx", model="SIM"))[simple.SUMMARY]
    rows = list(ws.iter_rows(values_only=True))
    found = [r for r in rows if r[0] == "Explained: assembly parts"]
    assert found and found[0][1] == 3
    assert [r[0] for r in rows if r[0] in ("Phantom", "Assembly", "Master BOM")] == ["Master BOM", "Phantom",
                                                                                      "Assembly"]


# ------------------------------------------------ the shut-off valve group (jacob's screenshot, 2026-12-16)

VALVE_TREE = [
    (1, "798000-87", "GRP,VLV,SERV,CPLT,D54L,TNDM", "", 1, "EA", {"pur_or_mfg": "M", "prod_cat": "099"}),
    (2, "792301-03", "GSKT,VLV,DN50,D76 X D61 X 1", "", 1, "EA", {}),
    (2, "792301-02", "OBS-REPLACED BY 792301-03 GSKT,VLV", "", 1, "EA", {"activity_fg": "O"}),  # inactive
    (2, "792303-02", "GSKT,SLDR BSHG,D54,D75XD61X2", "", 1, "EA", {}),
    (2, "796712-02", "FLG,CNTR,DN50", "", 1, "EA", {}),
    (1, "792822-05", "KIT,GSKT,SLDR BSHG,D54L", "", 1, "EA", _M),  # SAP: one part, not a phantom
    (2, "792303-02", "GSKT,SLDR BSHG,D54,D75XD61X2", "", 1, "EA", {}),
    (2, "792301-03", "GSKT,VLV,DN50,D76 X D61 X 1", "", 1, "EA", {}),
]
VALVE_SAP = [
    ("79282205", "Kit gaskets solder bush", "1", "PC", ""),
    ("79800087", "Shut off valve-VGA-PS35", "1", "PC", "X"),
    ("79230103", "Gasket shut off valve DN 50", "1", "PC", ""),
    ("79230302", "Gasket solder bush D54", "1", "PC", ""),
    ("79671202", "Counter-flange DN 50", "1", "PC", ""),
]


@pytest.fixture(scope="module")
def valve():
    m = load_macola_frame(syn.macola_query_result(model=MODEL, tree=VALVE_TREE), model=MODEL)
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    s = load_sap_rawdata(pd.DataFrame([[f"{(i + 1) * 10:04d}", *r[:4], "L", r[4]] for i, r in enumerate(VALVE_SAP)],
                                      columns=cols), source_name="BOM_6010_100099987_20261216.xlsx")
    return simple.build(run_comparison(m, s), m, s)


@pytest.mark.parametrize("mac,sap", [("792301-03", "79230103"), ("792303-02", "79230302")])
def test_valve_gaskets_also_in_an_assembly_are_a_match_not_red(valve, mac, sap):
    # was red 'Different' with only '1 more Macola line(s) inactive, not compared.': the part total counted
    # the copies inside kit 792822-05, which SAP issues as one part
    row = _row(valve, mac, sap)
    assert row["Result"] == simple.SAME
    assert row["Reason"] == ("Macola also has this part inside assembly 792822-05, which SAP issues as one part; "
                             "not counted here (see that row).")
    assert "inactive" not in row["Reason"]


@pytest.mark.parametrize("mac", ["792301-03", "792303-02"])
def test_valve_gaskets_inside_the_kit_are_explained(valve, mac):
    row = _row(valve[valve["SAP number"] == ""], mac)
    assert row["Result"] == simple.EXPLAINED and row["Reason"].startswith("Part of assembly 792822-05 (SAP 79282205).")
    assert "Number change" not in row["Reason"] and "inactive" not in row["Reason"]


def test_inactive_line_is_reference_only(valve):
    assert _row(valve, "792301-02")["Reason"] == simple.INACTIVE_REASON
