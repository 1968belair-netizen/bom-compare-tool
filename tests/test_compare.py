import pandas as pd
import pytest

import synthetic_boms as syn
from bom_compare.compare import (
    CONVERTED_MATCH, INACTIVE_IN_MACOLA, MATCH, MISSING_IN_MACOLA, MISSING_IN_SAP, QTY_DIFFERS, UNIT_MISMATCH,
    compare_layer1, layer1_leaf_ids,
)
from bom_compare.macola_loader import load_macola_frame
from bom_compare.sap_loader import load_sap_rawdata
from bom_compare.units import UnitMap


def _status(run):
    return dict(zip(run.side_by_side["Part"], run.side_by_side["Status"]))


def _row(run, part):
    return run.side_by_side[run.side_by_side["Part"] == part].iloc[0]


def test_all_expected_statuses(run):
    assert _status(run) == syn.EXPECTED_STATUS


def test_ea_pc_match_shows_both_units(run):
    r = _row(run, "70000101")
    assert (r["Status"], r["Macola unit"], r["SAP unit"]) == (MATCH, "EA", "PC")


def test_oil_ga_vs_l_converted_and_flagged(run):
    r = _row(run, "70000140")
    assert r["Status"] == CONVERTED_MATCH
    assert r["Severity"] == "Review"
    assert (r["Macola qty"], r["Macola unit"], r["SAP qty"], r["SAP unit"]) == (0.7, "GA", 2.6, "L")
    assert r["SAP qty in Macola unit"] == pytest.approx(2.6 / 3.78541, rel=1e-6)


def test_conversion_outside_tolerance_is_qty_differs(macola, sap):
    run = compare_layer1(macola.lines, sap.lines, UnitMap(tolerance=0.01))
    r = run.table[run.table["Part"] == "70000140"].iloc[0]
    assert r["Status"] == QTY_DIFFERS and "Outside" in r["Note"]


def test_kg_never_converted(run):
    assert _row(run, "70000150")["Status"] == UNIT_MISMATCH


def test_qty_differs(run):
    r = _row(run, "70000170")
    assert r["Status"] == QTY_DIFFERS and r["Difference"] == 1


def test_duplicate_lines_summed(run):
    r = _row(run, "70000122")
    assert r["Macola qty"] == 4 and r["Status"] == MATCH
    assert r["Macola lines"].count(",") == 1  # both input lines traced


def test_flattened_through_subassembly_and_phantom(run):
    assert _row(run, "70000103")["Macola qty"] == 4  # 1 per piston/rod x 4
    assert _row(run, "70000103")["Status"] == MISSING_IN_SAP
    assert _row(run, "70000102")["Status"] == MISSING_IN_MACOLA  # single part in SAP


def test_empty_phantom_compared_as_part(run):
    r = _row(run, "70800200")
    assert r["Status"] == MISSING_IN_MACOLA and "no components" in r["Note"]


def test_replaced_by_still_compared(run):
    # SAP carries the replacement 70000162 named in the description: one row, counted as a match
    r = _row(run, "70000161")
    assert r["Status"] == CONVERTED_MATCH and r["SAP number"] == "000000000070000162"
    assert "replacement" in r["Note"] and r["Replaced by (from description)"] == "700001-62-2K"


def test_mixed_units_on_one_side_go_to_review():
    m = syn.macola_query_result()
    extra = m[m["component"] == "700001-30"].copy()
    extra["line_uom"] = "FT"
    m = pd.concat([m, extra], ignore_index=True)
    run = compare_layer1(load_macola_frame(m).lines, load_sap_rawdata(syn.sap_rawdata()).lines)
    r = run.table[run.table["Part"] == "70000130"].iloc[0]
    assert r["Status"] == UNIT_MISMATCH and r["Macola unit"] == "EA + FT"


def test_discrepancies_are_all_non_matches(run):
    assert set(run.discrepancies["Status"]) == set(_status(run).values()) - {MATCH}
    assert len(run.discrepancies) == sum(v != MATCH for v in syn.EXPECTED_STATUS.values())


def test_categories(run):
    pk = run.packaging.set_index("Part")
    assert pk.loc["70000190", "Category"] == "Packaging"  # moved to 'Packaging (separate review)'
    assert pk.loc["70000190", "Severity"] == "Review"
    assert dict(zip(run.packaging["Part"], run.packaging["Status"])) == syn.EXPECTED_PACKAGING
    assert "70000190" not in set(run.side_by_side["Part"])
    assert _row(run, "70000140")["Category"] == "Oil"
    assert _row(run, "70000150")["Category"] == "Paint"


def test_dashed_macola_numbers_match_sap(run):
    r = _row(run, "70000101")
    assert r["Status"] == MATCH and r["SAP qty"] == 1


def test_both_original_numbers_shown(run):
    r = _row(run, "70000101")
    assert (r["Macola number"], r["SAP number"]) == ("700001-01", "000000000070000101")
    assert _row(run, "70000103")["SAP number"] == ""


def test_only_active_lines_compared(run, macola):
    parts = set(run.side_by_side["Part"])
    assert not {"70000160", "70000166", "70000175"} & parts  # inactive, Macola only
    all_macola_ids = run.side_by_side["Macola lines"].str.cat(sep=", ")
    inactive_ids = macola.lines.loc[macola.lines["is_inactive"], "line_id"]
    assert not set(map(str, inactive_ids)) & set(all_macola_ids.split(", "))
    assert len(macola.lines) == 33  # still in the line table: nothing dropped


def test_sap_part_inactive_in_macola_is_a_finding(run):
    # case A: 70000196 starts on the same parent the day 70000195 ended (hand check 2026-12-04)
    r = _row(run, "70000195")
    assert r["Status"] == "SAP uses a part obsolete in Macola" and r["Severity"] == "High"
    assert "ended 2026-06-01" in r["Note"] and "Macola uses 70000196" in r["Note"]
    assert "Verify which part BITZER US should use." in r["Note"]
    assert r["Macola number"] == "70000195" and r["Macola inactive lines"]
    assert _row(run, "70000196")["Status"] == "Replacement not in SAP (SAP uses the old part)"


def test_active_group_whose_children_are_all_inactive_becomes_a_part(macola, sap):
    lines = macola.lines.copy()
    kids = lines["parent_line_id"] == int(lines.loc[lines["part"] == "70000110", "line_id"].iloc[0])
    lines.loc[kids, "is_inactive"] = True
    lid = int(lines.loc[lines["part"] == "70000110", "line_id"].iloc[0])
    assert lid in layer1_leaf_ids(lines)
    table = compare_layer1(lines, sap.lines).table
    assert table.loc[table["Part"] == "70000110", "Status"].iloc[0] == MATCH


def test_inactive_line_of_an_active_part_is_noted(sap):
    m = syn.macola_query_result()
    extra = m[m["component"] == "70000180"].copy()
    extra["activity_fg"] = "O"
    extra["active_path"] = 0
    m = load_macola_frame(pd.concat([m, extra], ignore_index=True))
    r = compare_layer1(m.lines, sap.lines).table
    r = r[r["Part"] == "70000180"].iloc[0]
    assert r["Status"] == MATCH and "1 more Macola line(s) inactive" in r["Note"]


def test_packaging_category():
    """jacob 2026-12-03: boxes, skids, bags and packaging/shipping labels are 'Packaging'; a terminal box is not."""
    from bom_compare.categories import categorize
    from bom_compare.parttypes import default
    v = default()
    for d in ("BOX,PACKAGING", "SKID,WOOD", "BAG,POLY", "LBL,SHIPPING", "Box", "LABEL,CARTON", "LBL,PACKAGING"):
        assert categorize(d, v.part_type(d)) == "Packaging", d
    # laptop rerun 2026-12-03: gaskets for the terminal box and product labels are not packaging
    for d in ("BOX,TERM", "Electr.terminal box", "LBL,WARNING", "GSKT,BOX TERM", "GSKT,BOX TERM,6MM",
              "LBL,BOX,4HTE", "LBL,ROTATION"):
        assert categorize(d, v.part_type(d)) != "Packaging", d
