from bom_compare.normalize import header_key, normalize_part, normalize_unit, to_number, to_text


def test_part_numbers_are_text_and_trimmed():
    assert normalize_part("  30807235  ") == "30807235"
    assert normalize_part(30807235.0) == "30807235"  # Excel turned it into a number
    assert normalize_part(30807235) == "30807235"
    assert normalize_part("372145016mm") == "372145016MM"


def test_sap_leading_zeros_stripped_only_for_all_digit_numbers():
    assert normalize_part("000000000100036126", strip_leading_zeros=True) == "100036126"
    assert normalize_part("000000000070000180", strip_leading_zeros=True) == "70000180"
    assert normalize_part("099002102X", strip_leading_zeros=True) == "099002102X"


def test_macola_leading_zeros_kept():
    assert normalize_part("099002102X") == "099002102X"
    assert normalize_part("0700") == "0700"


def test_units_and_numbers():
    assert normalize_unit(" ea ") == "EA"
    assert to_number("2,6") == 2.6
    assert to_number("1.234,5") == 1234.5
    assert to_number("1,234.5") == 1234.5
    assert to_number("") == 0.0
    assert to_number(None) == 0.0
    assert to_text(float("nan")) == ""
    assert header_key("  Base Unit  of Measure ") == "base unit of measure"


def test_dash_stripping():
    assert normalize_part("308072-35", strip_dashes=True) == "30807235"
    assert normalize_part("308072-35") == "308072-35"


def test_match_key_for_matching_only():
    from bom_compare.normalize import match_key, original_number
    assert match_key("308072-35") == "30807235"
    assert match_key("000000000100036126") == "100036126"
    assert match_key("099002102X") == "099002102X"
    assert match_key("0990-02") == "99002"
    assert match_key(30807235.0) == "30807235"
    assert match_key(" 910011-50-2k ") == "910011502K"
    assert original_number(" 308072-35 ") == "308072-35"
