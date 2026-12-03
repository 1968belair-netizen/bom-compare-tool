import pandas as pd
import pytest

import synthetic_boms as syn
from bom_compare.sap_loader import load_sap_file, load_sap_rawdata, parse_file_name


def _line(sap, part):
    rows = sap.lines[sap.lines["part"] == part]
    assert len(rows) == 1, part
    return rows.iloc[0]


def test_fixture_has_37_columns():
    assert len(syn.sap_rawdata().columns) == 37


def test_every_row_loaded(sap):
    assert len(sap.lines) == len(syn.sap_rawdata()) == sap.raw_row_count


def test_leading_zeros_stripped_and_raw_kept(sap):
    row = _line(sap, "70000180")
    assert row["part_raw"] == "000000000070000180"


def test_phantoms_marked(sap):
    phantoms = set(sap.lines.loc[sap.lines["is_phantom"], "part"])
    assert phantoms == {"70800100", "70800120", "70800200", "70800300", "70800310", "70800400", "70800410"}


def test_tree_from_order_level_and_path(sap):
    assert _line(sap, "70000107")["path"] == "70800100 > 70000107"
    assert _line(sap, "70000123")["path"] == "70800120 > 70000123"
    assert _line(sap, "70000110")["level"] == 1


def test_nested_phantom(sap):
    rivet = _line(sap, "70000411")
    assert rivet["path"] == "70800400 > 70800410 > 70000411"
    assert rivet["level"] == 3


def test_empty_phantom_has_no_children(sap):
    assert not _line(sap, "70800200")["has_children"]
    assert _line(sap, "70800100")["has_children"]


def test_decimal_comma_quantity(sap):
    assert _line(sap, "70000140")["qty_extended"] == pytest.approx(2.6)


def test_order_qty_divides(sap):
    s2 = load_sap_rawdata(syn.sap_rawdata(), order_qty=2)
    assert s2.lines.loc[s2.lines["part"] == "70000107", "qty_extended"].iloc[0] == 4


def test_unresolved_path_kept_and_flagged():
    df = syn.sap_rawdata()
    df.loc[df["Material"] == "000000000070000107", "Order path"] = "99"
    s = load_sap_rawdata(df)
    assert len(s.lines) == len(df)
    assert any(a["type"] == "Order path not resolved" and a["part"] == "70000107" for a in s.anomalies)
    assert s.lines.loc[s.lines["part"] == "70000107", "level"].iloc[0] == 1


def test_path_can_refer_to_phantom_material():
    df = syn.sap_rawdata()
    df.loc[df["Material"] == "000000000070000107", "Order path"] = "70800100"
    s = load_sap_rawdata(df)
    assert s.lines.loc[s.lines["part"] == "70000107", "path"].iloc[0] == "70800100 > 70000107"


def test_headers_matched_loosely():
    df = syn.sap_rawdata().rename(columns={"Phantom item": " phantom  ITEM "})
    assert load_sap_rawdata(df).lines["is_phantom"].sum() == 7


def test_missing_required_column():
    with pytest.raises(ValueError, match="Order path"):
        load_sap_rawdata(syn.sap_rawdata().drop(columns=["Order path"]))


def test_header_and_file_name(sap):
    assert sap.header["order"] == syn.SAP_ORDER
    assert sap.header["plant"] == syn.SAP_PLANT
    info = parse_file_name("4HTE-15-2NU-0K_BoM_100036126_6010_20261202.xlsx")
    assert info == {"model": "4HTE-15-2NU-0K", "material": "100036126", "plant": "6010", "date": "20261202"}
    assert parse_file_name("random.xlsx") == {}


def test_reads_xlsx_as_text(tmp_path):
    path = tmp_path / syn.SAP_FILE_NAME
    with pd.ExcelWriter(path) as w:
        pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="Header", index=False)
        syn.sap_rawdata().to_excel(w, sheet_name="RawData", index=False)
    s = load_sap_file(path)
    assert len(s.lines) == 25
    assert s.header["file_model"] == syn.MACOLA_MODEL
