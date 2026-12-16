import pandas as pd
import pytest

from bom_compare.units import KIND_CONVERT, KIND_EQUIVALENT, UnitMap


def test_ea_equals_pc_both_ways():
    um = UnitMap()
    assert um.lookup("EA", "PC").kind == KIND_EQUIVALENT
    assert um.lookup("PC", "EA").factor == 1.0


def test_ga_to_l_is_a_flagged_conversion_when_the_map_has_it():
    um = UnitMap(rows=[("GA", "L", 3.78541, KIND_CONVERT, "added by the user")])
    c = um.lookup("GA", "L")
    assert c.kind == KIND_CONVERT and c.factor == pytest.approx(3.78541)
    assert um.lookup("L", "GA").factor == pytest.approx(1 / 3.78541)


def test_default_map_ga_equals_gal_and_has_no_litre_conversion():
    # the test conftest adds litre rows for the fixtures; read the real defaults straight from the source
    import importlib
    rows = importlib.import_module("bom_compare.units").DEFAULT_UNIT_MAP_ROWS
    real = [r for r in rows if r[5:] == () and r[4] != "test only"]
    um = UnitMap(rows=real)
    assert um.lookup("GA", "GAL").kind == KIND_EQUIVALENT and um.lookup("GAL", "GA").factor == 1.0
    assert um.lookup("GA", "L") is None and um.lookup("GAL", "L") is None
    assert um.lookup("KG", "GAL") is None


def test_kg_is_never_converted_even_if_mapped():
    um = UnitMap(rows=[("KG", "GA", 0.3, KIND_CONVERT, "bad idea")])
    assert um.lookup("KG", "GA") is None
    assert um.lookup("GA", "KG") is None
    assert um.lookup("KG", "KG").factor == 1.0  # same unit is fine


def test_unknown_pair_not_converted():
    assert UnitMap().lookup("EA", "M") is None
    assert UnitMap().lookup("FT", "PC") is None


def test_unit_map_round_trips_through_sheet():
    frame = UnitMap().to_frame()
    frame.loc[len(frame)] = ["FT", "M", 0.3048, "convert", "added by user"]
    um = UnitMap.from_frame(frame.astype(str))
    assert um.lookup("FT", "M").factor == pytest.approx(0.3048)
    assert um.lookup("EA", "PC").kind == KIND_EQUIVALENT


def test_unit_map_rejects_bad_kind():
    frame = pd.DataFrame([["A", "B", "1", "maybe", ""]], columns=UnitMap().to_frame().columns)
    with pytest.raises(ValueError):
        UnitMap.from_frame(frame)
