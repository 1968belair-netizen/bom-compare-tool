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
    assert phantoms == {"70800100", "70800120", "70800200", "70800300", "70800310", "70800400", "70800410", "70800500", "70800600"}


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
    # fallback for layouts not seen yet: one level below the phantom, path = phantom material
    df.loc[df["Material"] == "000000000070000107", ["Order level", "Order path"]] = [" 2", "70800100"]
    s = load_sap_rawdata(df)
    assert s.lines.loc[s.lines["part"] == "70000107", "path"].iloc[0] == "70800100 > 70000107"


def test_headers_matched_loosely():
    df = syn.sap_rawdata().rename(columns={"Phantom item": " phantom  ITEM "})
    assert load_sap_rawdata(df).lines["is_phantom"].sum() == 9


def test_missing_required_column():
    with pytest.raises(ValueError, match="Order path"):
        load_sap_rawdata(syn.sap_rawdata().drop(columns=["Order path"]))


def test_header_and_file_name(sap, tmp_path):
    assert sap.header["plant"] == syn.SAP_PLANT
    s = load_sap_file(syn.write_sap_file(tmp_path / syn.SAP_FILE_NAME))
    assert s.header["order"] == syn.SAP_ORDER  # real exports carry the order in RawHeader
    assert s.header["material"] == "900000100"
    info = parse_file_name("4HTE-15-2NU-0K_BoM_100036126_6010_20261202.xlsx")
    assert info == {"model": "4HTE-15-2NU-0K", "material": "100036126", "plant": "6010", "date": "20261202"}
    assert parse_file_name("random.xlsx") == {}


def test_reads_xlsx_as_text(tmp_path):
    path = tmp_path / syn.SAP_FILE_NAME
    with pd.ExcelWriter(path) as w:
        pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="Header", index=False)
        syn.sap_rawdata().to_excel(w, sheet_name="RawData", index=False)
    s = load_sap_file(path)
    assert len(s.lines) == 34
    assert s.header["file_model"] == syn.MACOLA_MODEL


# --- Real export layout (checked 2026-12-03 on the laptop, fake numbers here) ---
# The phantom row itself has Order level 1 and Order path P; its components
# follow it with the SAME level 1 and path P. Direct components have both blank.
def _real_layout_frame():
    df = syn.sap_rawdata().iloc[0:0].copy()
    rows = [
        # material, phantom, level, path, qty, unit
        ("70000901", "", "", "", "1", "PC"),        # direct component
        ("70809100", "X", " 1", " 1", "1", "PC"),  # empty phantom
        ("70809200", "X", " 1", " 2", "1", "PC"),  # phantom with 2 components
        ("70000921", "", " 1", " 2", "4", "PC"),
        ("70000922", "", " 1", " 2", "2", "PC"),
        ("70809300", "X", " 1", " 3", "2.6", "L"),  # phantom with a unit other than PC
        ("70000931", "", " 1", " 3", "2.6", "L"),
    ]
    for m, ph, lvl, path, qty, unit in rows:
        df.loc[len(df), ["Material", "Phantom item", "Order level", "Order path",
                         "Requirement Quantity", "Base Unit of Measure"]] = [m, ph, lvl, path, qty, unit]
    return df.fillna("")


def test_real_layout_links_components_to_same_level_and_path():
    s = load_sap_rawdata(_real_layout_frame())
    assert s.anomalies == []
    assert len(s.lines) == 7
    assert _line(s, "70000921")["path"] == "70809200 > 70000921"
    assert _line(s, "70000931")["path"] == "70809300 > 70000931"
    assert _line(s, "70809200")["level"] == 1 and _line(s, "70000921")["level"] == 2
    assert _line(s, "70000901")["level"] == 1
    assert not _line(s, "70809100")["has_children"]
    assert _line(s, "70809200")["has_children"]


def test_order_header_read_from_rawheader(tmp_path):
    path = tmp_path / syn.SAP_FILE_NAME
    header = pd.DataFrame([
        ["S", "Order:", "90000001"], ["S", "Order Type:", "ZP01"], ["S", "Plant:", "9999"],
        ["S", "Material:", "000000000700099999 FAKE MODEL,TEXT"],
        ["S", "Quantity:", "                 2 PC"], ["S", "Basic Finish Date:", "2030-01-01"],
    ])
    with pd.ExcelWriter(path) as w:
        _real_layout_frame().to_excel(w, sheet_name="RawData", index=False)
        header.to_excel(w, sheet_name="RawHeader", index=False, header=False)
    s = load_sap_file(path)
    assert s.header["order"] == "90000001"
    assert s.header["material"] == "700099999"
    assert s.header["material_description"] == "FAKE MODEL,TEXT"
    assert s.header["order_qty_header"] == 2 and s.header["order_unit"] == "PC"
    assert _line(s, "70000921")["qty_extended"] == 2  # 4 for the order / 2 compressors


def test_order_level_and_path_kept_in_line_table(sap, macola):
    row = _line(sap, "70000301")
    assert (row["order_level"], row["order_path"]) == (1, "4")  # trimmed from " 1" / " 4"
    assert _line(sap, "70000411")["order_level"] == 2
    direct = _line(sap, "70000110")
    assert (direct["order_level"], direct["order_path"]) == (0, "")
    assert macola.lines["order_path"].eq("").all() and macola.lines["order_level"].isna().all()


def test_layer2_twin_location_shows_order_path(sap):
    from bom_compare.groups import physical_parts_by_description
    where = dict(physical_parts_by_description(sap.lines)[next(
        k for k, v in physical_parts_by_description(sap.lines).items() if v[0][0].endswith("70000301"))])
    assert "Order path 4" in next(iter(where.values()))


def test_inline_headers_equal_the_committed_real_headers():
    from pathlib import Path
    path = Path(__file__).resolve().parent / "fixtures" / "sap_rawdata_headers.txt"
    real = [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    assert syn.SAP_RAWDATA_HEADERS == real
