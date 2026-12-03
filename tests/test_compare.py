import pandas as pd
import pytest

import synthetic_boms as syn
from bom_compare.compare import (
    CONVERTED_MATCH, MATCH, MISSING_IN_MACOLA, MISSING_IN_SAP, QTY_DIFFERS, UNIT_MISMATCH, compare_layer1,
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


def test_qty_zero_and_replaced_by_still_compared(run):
    assert _row(run, "70000160")["Status"] == MISSING_IN_SAP
    assert _row(run, "70000161")["Status"] == MISSING_IN_SAP


def test_mixed_units_on_one_side_go_to_review():
    m = syn.macola_query_result()
    extra = m[m["component"] == "700001-30"].copy()
    extra["uom"] = "FT"
    m = pd.concat([m, extra], ignore_index=True)
    run = compare_layer1(load_macola_frame(m).lines, load_sap_rawdata(syn.sap_rawdata()).lines)
    r = run.table[run.table["Part"] == "70000130"].iloc[0]
    assert r["Status"] == UNIT_MISMATCH and r["Macola unit"] == "EA + FT"


def test_discrepancies_are_all_non_matches(run):
    assert set(run.discrepancies["Status"]) == set(_status(run).values()) - {MATCH}
    assert len(run.discrepancies) == sum(v != MATCH for v in syn.EXPECTED_STATUS.values())


def test_categories(run):
    assert _row(run, "70000190")["Category"] == "Packaging"
    assert _row(run, "70000140")["Category"] == "Oil"
    assert _row(run, "70000150")["Category"] == "Paint"


def test_dashed_macola_numbers_match_sap(run):
    r = _row(run, "70000101")
    assert r["Status"] == MATCH and r["SAP qty"] == 1


def test_inactive_line_still_compared_and_noted(sap):
    from bom_compare import macola_loader
    cmap = dict(macola_loader.MACOLA_COLUMNS, obsolete="obsolete")
    m = load_macola_frame(syn.macola_query_result(), column_map=cmap)
    table = compare_layer1(m.lines, sap.lines).table
    r = table[table["Part"] == "70000160"].iloc[0]
    assert r["Status"] == MISSING_IN_SAP and "obsolete/inactive" in r["Note"]
