"""Rule 11 (jacob 2026-12-14): Macola lines inside an assembly that SAP may deliver to production assembled
stay Check with a possible explanation in the note.

Mirrors the real 6GE-34 finding (Macola 302238-40 piston/rod assembly, SAP 30223840 one part) with FAKE
numbers (79xxxx) and invented descriptions. Synthetic data only.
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
def test_children_of_non_phantom_assembly_stay_check_with_possible_explanation(table, child):
    row = _row(table, child)
    assert row["SAP number"] == "" and row["Result"] == simple.CHECK
    assert row["Reason"] == ("Inside SAP 79323840 (Macola 793238-40); the SAP export lists it as one part, not its "
                             "contents. Possible explanation (SAP line is a non-phantom single part): SAP may "
                             "deliver assembly 79323840 to production already assembled (listed as one part), so "
                             "its components are not in the SAP production BOM. Confirm.")
    assert "total Macola" not in row["Reason"]  # left out of the per-part totals


def test_assembly_row_itself_is_still_compared(table):
    assert _row(table, "793238-40", "79323840")["Result"] == simple.GROUP


@pytest.mark.parametrize("child", ["793431-01", "793432-01"])
def test_contents_of_phantom_without_contents_stay_check(table, child):
    row = _row(table, child)
    assert row["Result"] in (simple.CHECK, simple.DIFFERENT)
    assert row["Reason"].startswith("Inside SAP 79343006 (Macola 793430-06); it is a SAP phantom with "
                                    "no contents in the export, so this part is not issued.")
    assert simple.ASSEMBLED_TAG not in row["Reason"]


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


def test_summary_counts_delivered_assembled(table, tmp_path):
    assert simple.assembled_count(table) == 3
    ws = load_workbook(simple.write_workbook(table, tmp_path / "a.xlsx", model="SIM"))[simple.SUMMARY]
    found = [r for r in ws.iter_rows(values_only=True) if r[0] == "Check: maybe delivered assembled"]
    assert found and found[0][1] == 3
