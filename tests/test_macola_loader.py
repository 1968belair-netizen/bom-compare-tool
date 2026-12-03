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


# ---- settings from Macola discovery (unconfirmed, configurable) ----

def test_dashes_stripped_by_default_raw_kept(macola):
    row = _line(macola, "70000101")
    assert row["part_raw"] == "700001-01"
    assert _line(macola, "70000103")["path"] == "70000100 > 70000102 > 70000103"
    assert any("dashes stripped" in w for w in macola.warnings)


def test_dash_stripping_can_be_turned_off():
    m = load_macola_frame(syn.macola_query_result(), strip_dashes=False)
    assert "700001-01" in set(m.lines["part"])
    assert _line(m, "700001-03")["path"] == "70000100 > 70000102 > 700001-03"


def _cmap(**extra):
    return dict(macola_loader.MACOLA_COLUMNS, **extra)


def test_group_evidence_manufactured_non_stocked_with_components():
    m = load_macola_frame(syn.macola_query_result(), column_map=_cmap(make_buy="make_buy", stocked="stocked"))
    assert "manufactured, non-stocked" in _line(m, "70000102")["phantom_evidence"]
    assert _line(m, "70000102")["is_phantom"]
    assert not _line(m, "70000130")["is_phantom"]  # purchased, stocked, no components
    assert not any("No Macola phantom flag" in w for w in m.warnings)


def test_qty_already_extended_not_multiplied_again():
    df = syn.macola_query_result().drop(columns=["qty_extended"])
    df["qty_per_parent"] = syn.macola_query_result()["qty_extended"]
    m = load_macola_frame(df, qty_is_extended=True)
    assert _line(m, "70000103")["qty_extended"] == 4
    m2 = load_macola_frame(df, qty_is_extended=False)
    assert _line(m2, "70000103")["qty_extended"] == 16  # wrong setting multiplies twice


def test_obsolete_lines_kept_and_marked():
    m = load_macola_frame(syn.macola_query_result(), column_map=_cmap(obsolete="obsolete"))
    assert len(m.lines) == len(syn.macola_query_result())
    assert _line(m, "70000160")["is_inactive"]
    assert m.lines["is_inactive"].sum() == 1
