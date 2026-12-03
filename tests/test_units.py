import pandas as pd
import pytest

from bom_compare.units import KIND_CONVERT, KIND_EQUIVALENT, UnitMap


def test_ea_equals_pc_both_ways():
    um = UnitMap()
    assert um.lookup("EA", "PC").kind == KIND_EQUIVALENT
    assert um.lookup("PC", "EA").factor == 1.0


def test_ga_to_l_is_a_flagged_conversion():
    c = UnitMap().lookup("GA", "L")
    assert c.kind == KIND_CONVERT and c.factor == pytest.approx(3.78541)
    assert UnitMap().lookup("L", "GA").factor == pytest.approx(1 / 3.78541)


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
