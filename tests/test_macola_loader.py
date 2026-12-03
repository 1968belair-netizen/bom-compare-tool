import pytest

import synthetic_boms as syn
from bom_compare import macola_loader
from bom_compare.macola_loader import load_macola_frame


def _line(m, part):
    return m.lines[m.lines["part"] == part].iloc[0]


def test_every_row_loaded(macola):
    assert len(macola.lines) == len(syn.macola_query_result())


def test_placeholder_warning_until_confirmed(macola):
    assert macola_loader.MACOLA_COLUMNS_CONFIRMED is False
    assert any("PLACEHOLDER" in w for w in macola.warnings)


def test_tree_and_extended_qty(macola):
    piston = _line(macola, "70000103")
    assert piston["path"] == "70000100 > 70000102 > 70000103"
    assert piston["level"] == 3
    assert piston["qty_extended"] == 4
    assert _line(macola, "70000111")["qty_extended"] == 2


def test_grp_description_marks_phantom(macola):
    assert _line(macola, "70000100")["is_phantom"]
    assert "GRP" in _line(macola, "70000100")["phantom_evidence"]
    sub = _line(macola, "70000102")
    assert not sub["is_phantom"] and sub["has_children"]
    assert "subassembly" in sub["phantom_evidence"]


def test_parents_from_level_when_no_path():
    df = syn.macola_query_result().drop(columns=["path", "qty_extended"])
    m = load_macola_frame(df)
    assert _line(m, "70000105")["path"] == "70000100 > 70000102 > 70000105"
    assert _line(m, "70000105")["qty_extended"] == 4


def test_custom_column_map_and_phantom_flag():
    df = syn.macola_query_result().rename(columns={"component": "comp_item_no", "uom": "stocking_uom"})
    df["kit_flag"] = ""
    df.loc[df["comp_item_no"] == "70000120", "kit_flag"] = "Y"
    cmap = dict(macola_loader.MACOLA_COLUMNS, component="comp_item_no", unit="stocking_uom", phantom_flag="kit_flag")
    m = load_macola_frame(df, column_map=cmap)
    assert "flag" in _line(m, "70000120")["phantom_evidence"]
    assert _line(m, "70000121")["unit"] == "EA"
    assert not any("PLACEHOLDER" in w for w in m.warnings)


def test_missing_required_column():
    with pytest.raises(ValueError):
        load_macola_frame(syn.macola_query_result().drop(columns=["component"]))


def test_odd_part_formats_kept_as_text():
    df = syn.macola_query_result()
    df.loc[0, "component"] = "099002102X"
    m = load_macola_frame(df)
    assert m.lines.loc[0, "part"] == "099002102X"
