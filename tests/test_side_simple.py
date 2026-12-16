"""Simple Side by side (jacob 2026-12-14): the five rules on a synthetic pair. Synthetic data only."""

import pytest
from openpyxl import load_workbook

import side_rules as f
from bom_compare import simple
from bom_compare.macola_loader import load_macola_frame
from bom_compare.report import run_comparison
from bom_compare.sap_loader import load_sap_rawdata


@pytest.fixture(scope="module")
def table():
    m = load_macola_frame(f.macola_frame(), model=f.MODEL)
    s = load_sap_rawdata(f.sap_frame(), source_name=f.SAP_FILE_NAME)
    return simple.build(run_comparison(m, s), m, s)


def _row(table, macola="", sap=""):
    t = table
    if macola:
        t = t[t["Macola number"] == macola]
    if sap:
        t = t[t["SAP number"] == sap]
    assert len(t) >= 1, (macola, sap)
    return t.iloc[0]


def test_obsolete_replacements_pair_on_one_row(table):
    # Macola on the replacement, SAP still on the old number: Check, never green (jacob 2026-12-14)
    r = _row(table, "790002-02", "79000201")
    assert r["Result"] == simple.CHECK and "replaces 790002-01" in r["Reason"]
    assert "Confirm they are the same part" in r["Reason"]
    # Macola on the obsolete number, SAP on the new one: explained
    r = _row(table, "790003-01", "79000305")
    assert r["Result"] == simple.EXPLAINED and "replaced by 790003-05" in r["Reason"]


def test_motor_under_sap_motor_phantom(table):
    i = table.index[table["SAP number"] == "39800396"][0]
    assert table.loc[i, "Result"] == simple.GROUP
    nxt = table.loc[i + 1]
    assert nxt["Macola number"] == "790010-01" and nxt["Result"] == simple.EXPLAINED


def test_paint_drum_under_top_coat_and_other_paint_phantoms_hollowed(table):
    top = _row(table, sap="39809344")
    assert top["Result"] == simple.GROUP and top["Macola number"] == "099-9999-84"
    drum = _row(table, "791254-55", "59000696")
    assert drum["Result"] == simple.EXPLAINED and "Macola 0.085 GA" in drum["Reason"]
    for n in ("39809346", "59000697", "39809347", "39809348", "59000699"):
        assert _row(table, sap=n)["Result"] == simple.NOT_USED


def test_packaging_is_suggested_never_green(table):
    r = _row(table, "995-0001-03", "59000691")
    assert r["Result"] == simple.CHECK and "Proposed match, confirm" in r["Reason"] and "100%" in r["Reason"]
    st = _row(table, sap="59000700")
    assert st["Result"] == simple.CHECK and "sticker" in st["Reason"]
    assert simple.similarity("BAG,POLY,HEATSEAL,4X6,2MIL", "BAG POLY HEATSEAL 4x6 2MIL") == 1.0


def test_part_in_several_places_gets_totals_once_per_row(table):
    rows = table[table["Macola number"] == "792704-11"]
    assert len(rows) == 3
    assert all("total Macola 7, SAP 3" in x for x in rows["Reason"])
    assert all(x.count("total Macola") == 1 for x in rows["Reason"])
    assert list(rows["Result"]) == [simple.SAME, simple.SAME, simple.DIFFERENT]


def test_every_line_once_and_workbook(table, tmp_path):
    assert not (table["Result"] == "").any()
    path = simple.write_workbook(table, tmp_path / "x.xlsx", model=f.MODEL, sap_material="100099912")
    wb = load_workbook(path)
    assert wb.sheetnames == ["Summary", "Side by side"]
    ws = wb["Side by side"]
    assert ws.max_row == 2 + len(table)


def test_check_catches_a_dropped_line(table):
    m = load_macola_frame(f.macola_frame(), model=f.MODEL)
    s = load_sap_rawdata(f.sap_frame(), source_name=f.SAP_FILE_NAME)
    with pytest.raises(simple.SimpleCheckError):
        simple.check(table.iloc[1:], m.lines, s.lines)


# ---------------------------------------------------------------- 0.9.12 fixes (jacob's 4PE-12 run, 2026-12-14)

def test_packaging_with_supplier_noise_pairs_per_part_in_both_places(table):
    rows = table[table["Macola number"] == "995-0001-13"]
    assert list(rows["SAP number"]) == ["59000991", "59000991"]
    assert list(rows["Macola qty"]) == list(rows["SAP qty"]) == [2.0, 1.0]
    assert all(r == simple.CHECK for r in rows["Result"])
    assert all("Proposed match, confirm" in x and "total Macola 3, SAP 3 (same)" in x for x in rows["Reason"])
    zip_ = _row(table, "995-0001-09", "59000993")
    assert zip_["Result"] == simple.CHECK and "Proposed match" in zip_["Reason"]
    # a 3x5 bag is never proposed for a 4x6 bag
    assert (table.loc[table["Macola number"] == "995-0001-02", "SAP number"] == "").all()


def test_similarity_ignores_supplier_noise_but_not_sizes():
    a = "BAG,POLY,HEATSEAL,4x6,2MIL, S-947 / ** 1 box = 1000 ** VMI"
    assert simple.similarity(a, "BAG,POLY,HEATSEAL,4x6,2MIL,") >= 0.95
    assert simple.similarity("BAG,POLY,ZIPLOCK,5x7,4MIL #S-3120 **1 box = 1,000**VMI",
                             "BAG,POLY,ZIPLOCK,5x7,4MIL") >= 0.95
    assert simple.similarity("BAG,POLY,HEATSEAL,3x5,2MIL,VM S-943,1000/PK", "BAG,POLY,HEATSEAL,4x6,2MIL,") == 0


def test_kit_gasket_missing_in_sap_kit_is_not_paired_with_another_gasket(table):
    kit = table[(table["Macola number"] == "792704-11") & (table["Macola qty"] == 4.0)].iloc[0]
    assert kit["SAP number"] == "" and kit["Result"] == simple.DIFFERENT
    assert "Missing in SAP group 79283104" in kit["Reason"] and "total Macola 7, SAP 3" in kit["Reason"]
    assert _row(table, "792704-05", "79270405")["Result"] == simple.SAME  # the kit's other gasket
    for r in table[(table["Macola number"] == "792704-11") & (table["SAP number"] != "")]["Reason"]:
        assert "This row matches, but the part's total differs" in r


def test_replacement_in_several_places_pairs_by_place_not_by_position(table):
    # mirrors 37270411 / 37270401 (jacob 2026-12-14): SAP kit on the old number, Macola kit on the
    # replacement. Paired for visibility, orange Check, and the totals keep the two numbers apart.
    kit = _row(table, "792705-11", "79270501")
    assert kit["Macola qty"] == kit["SAP qty"] == 4.0 and kit["Result"] == simple.CHECK
    assert kit["Reason"].startswith("In 2 places: total Macola 5, SAP 1.")
    assert ("SAP uses 79270501; Macola uses 792705-11, which its description says replaces 792705-01. "
            "Confirm they are the same part; if yes, change 79270501 to 79270511 on the master BOM.") in kit["Reason"]
    assert "counted as one part" not in kit["Reason"]
    top = _row(table, "792705-11", "79270511")
    assert top["Macola qty"] == top["SAP qty"] == 1.0 and top["Result"] == simple.SAME
    assert "total Macola 5, SAP 1." in top["Reason"] and "(same)" not in top["Reason"]
    assert "see the Check row" in top["Reason"]


def test_motor_phantom_header_sits_above_the_motor_row(table):
    i = table.index[table["SAP number"] == "39800397"][0]
    assert table.loc[i, "Result"] == simple.GROUP
    j = table.index[table["Macola number"] == "796265-61"][0]
    assert table.loc[j, "SAP number"] == "79626561"
    between = table.loc[i + 1:j - 1]
    assert list(between["SAP number"]) == ["59070639"] and (between["Macola number"] == "").all()


def test_empty_paint_phantoms_hollowed_and_paint_units_explained(table):
    for n in ("39809349", "39809350"):
        assert _row(table, sap=n)["Result"] == simple.NOT_USED
    drum = _row(table, "791254-55", "59000696")
    assert "Macola 0.085 GA (= 0.322 L)" in drum["Reason"] and "KG is never converted" in drum["Reason"]


@pytest.mark.parametrize("macola,parent,pattern", [
    ("395235-01-X", "395235-01", "machining labour"), ("595235-00", "395235-01", "raw casting"),
    ("592371-50", "392371-25", "raw casting"), ("392371-25-X", "392371-25", "machining labour"),
    ("391115-01-X", "391115-01", "machining labour"), ("591115-00", "391115-01", "raw casting"),
])
def test_machining_and_raw_casting_lines_of_purchased_part_are_explained(table, macola, parent, pattern):
    # mirrors 305235-01, 302371-25, 301115-01 on the real 4PE-12 run (jacob 2026-12-14)
    row = _row(table, macola)
    assert row["SAP number"] == "" and row["Result"] == simple.EXPLAINED
    assert row["Reason"].startswith(f"{simple.MACHINING_RAW_TAG} of purchased part {parent} ({pattern}:")
    assert row["Reason"].endswith("as one part. Acceptable.")
    assert _row(table, parent, parent.replace("-", ""))["Result"] == simple.GROUP


@pytest.mark.parametrize("macola", ["797001-01", "597002-00", "397003-01-X", "391115-01-Y"])
def test_other_lines_inside_a_sap_single_part_are_assembly_parts(table, macola):
    row = _row(table, macola)
    assert simple.MACHINING_RAW_TAG not in row["Reason"]
    # rule 11 (jacob 2026-12-16): the SAP parts here are non-phantom single parts paired by number, so SAP
    # issues them to production as one part: explained
    assert row["Result"] == simple.EXPLAINED and row["Reason"].startswith(simple.ASSEMBLED_TAG)
    assert row["Reason"].endswith("Acceptable.")


def test_manufacturing_step_patterns():
    step = simple._manufacturing_step
    assert step("305235-01", "305235-01-X", "HSG,CVR,4VC..4NC-12,MACH LBR").startswith("machining labour")
    assert step("305235-01", "505235-00", "HSG,CVR,4VC..4NC.12,RAW CSTG").startswith("raw casting")
    assert step("302371-25", "502371-50", "HEAD,CYL,CE4,AIR,RAW CSTG NEW ECOLINE").startswith("raw casting")
    assert step("302371-25", "302371-25-X", "HEAD,CYL,CE4,AIR,MFLR,MACH LB NEW ECOLINE").startswith("machining")
    assert step("301115-01", "301115-01-X", "SHFT,ECC,C4,5-10HP,MACH LBR").startswith("machining labour")
    assert step("301115-01", "501115-00", "SHFT,ECC,RAW,5.5..20HP,PUMP").startswith("raw casting")
    assert step("305235-01", "505235-00", "HSG,CVR,4VC..4NC.12") == ""          # number alone is not enough
    assert step("305235-01", "305235-01-X", "HSG,CVR,4VC") == ""                # -X alone is not enough
    assert step("305235-01", "505236-00", "HSG,CVR,RAW CSTG") == ""             # other base number
    assert step("305235-01", "302371-25-X", "HEAD,CYL,MACH LBR") == ""          # -X of another part
    assert step("305235-01", "792704-11", "GSKT,FLAT,DRAW") == ""               # DRAW is not RAW


def test_summary_counts_machining_raw_lines(table, tmp_path):
    assert simple.machining_raw_count(table) == 6
    out = simple.write_workbook(table, tmp_path / "s.xlsx", model="SIM")
    ws = load_workbook(out)[simple.SUMMARY]
    found = [r for r in ws.iter_rows(values_only=True) if r[0] == "Explained: machining/raw lines"]
    assert found and found[0][1] == 6


def test_machining_raw_rule_with_layer2_kit_detection():
    # the app's path: layer 2 marks kit contents 'Inside SAP kit'; the -X / raw lines keep the machining
    # note, the others are rule 11 assembly parts
    from bom_compare import parttypes, pipeline
    from bom_compare.units import UnitMap
    m = load_macola_frame(f.macola_frame(), model=f.MODEL)
    s = load_sap_rawdata(f.sap_frame(), source_name=f.SAP_FILE_NAME)
    l2 = pipeline._layer2(m, s, None, UnitMap(), [], parttypes.from_frames(None, None), set())
    t = simple.build(run_comparison(m, s, UnitMap(), part_matches=l2.part_matches, group_map=l2.group_map,
                                    layer2_built=True), m, s)
    assert simple.machining_raw_count(t) == 6
    for num in ("797001-01", "597002-00", "397003-01-X", "391115-01-Y"):
        row = _row(t, num)
        assert row["Result"] == simple.EXPLAINED and row["Reason"].startswith(simple.ASSEMBLED_TAG), num


def test_paint_amounts_in_liters_with_both_original_quantities():
    import pandas as pd
    mk = lambda q, u: pd.Series({"qty_extended": q, "unit": u})
    kg_phantom = mk(0.295, "KG")
    # real 4PE-12 case: 0.085 GA vs 1 GAL under a 0.295 KG phantom -> converted, differ, basis explained
    t = simple._paint_amounts(mk(0.085, "GA"), mk(1, "GAL"), kg_phantom)
    assert t.startswith("Macola 0.085 GA (= 0.322 L); SAP 1 GAL (= 3.79 L).") and "the amounts differ" in t
    assert "counted by weight (0.295 KG)" in t and "KG is never converted" in t
    # same amount after conversion
    assert "Same amount after converting both to liters" in simple._paint_amounts(mk(1, "GA"), mk(3.785, "L"), kg_phantom)
    # KG is never converted
    assert "cannot be converted to liters" in simple._paint_amounts(mk(0.085, "GA"), mk(0.3, "KG"), kg_phantom)
