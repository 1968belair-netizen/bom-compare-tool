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
    r = _row(table, "790002-02", "79000201")
    assert r["Result"] == simple.EXPLAINED and "replaces 790002-01" in r["Reason"]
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
    assert drum["Result"] == simple.EXPLAINED and "not compared" in drum["Reason"]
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
