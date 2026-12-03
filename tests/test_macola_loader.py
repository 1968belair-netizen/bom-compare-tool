import datetime as dt

import pytest

import synthetic_boms as syn
from bom_compare import macola_loader
from bom_compare.macola_loader import load_macola_frame
from bom_compare.model import LINE_COLUMNS, SIGNALS_BOTH, SIGNALS_GRP_ONLY, SIGNALS_RULE_ONLY


def _line(m, part):
    return m.lines[m.lines["part"] == part].iloc[0]


def test_every_row_loaded_with_contract_columns(macola):
    assert len(macola.lines) == len(syn.macola_query_result())
    assert list(macola.lines.columns) == LINE_COLUMNS
    for col in ["part_original", "start_date", "end_date", "inactive_reason", "phantom_signals",
                "active_same_component", "seq_no"]:
        assert col in LINE_COLUMNS


def test_columns_confirmed_and_no_warnings_on_clean_query(macola):
    assert macola_loader.MACOLA_COLUMNS_CONFIRMED is True
    assert not hasattr(macola_loader, "MACOLA_QTY_IS_EXTENDED")
    assert macola.warnings == []
    assert macola.as_of == syn.AS_OF


def test_real_sql_aliases_are_mapped():
    sql = open(_sql_path()).read()
    for internal, alias in macola_loader.MACOLA_COLUMNS.items():
        assert alias in sql, f"{internal} -> {alias} not in the explosion query"


def _sql_path():
    from pathlib import Path
    return Path(__file__).resolve().parents[1] / "sql" / "macola_bom_explosion.sql"


def test_tree_and_extended_qty(macola):
    piston = _line(macola, "70000103")
    assert piston["path"] == "70000100 > 70000102 > 70000103"
    assert piston["level"] == 3
    assert piston["qty_extended"] == 4
    assert _line(macola, "70000111")["qty_extended"] == 2
    assert _line(macola, "70000102")["seq_no"] == 20


def test_extended_always_computed_from_qty_per_parent():
    df = syn.macola_query_result()
    df["qty_extended"] = 999  # wrong on purpose
    m = load_macola_frame(df)
    assert _line(m, "70000103")["qty_extended"] == 4
    assert any("qty_extended differs" in w for w in m.warnings)


def test_parents_from_level_when_no_sort_key():
    df = syn.macola_query_result().drop(columns=["sort_key", "path", "qty_extended"])
    m = load_macola_frame(df)
    assert _line(m, "70000105")["path"] == "70000100 > 70000102 > 70000105"
    assert _line(m, "70000105")["qty_extended"] == 4


def test_duplicate_component_keeps_separate_lines(macola):
    dup = macola.lines[macola.lines["part"] == "70000122"]
    assert len(dup) == 2
    assert len(set(dup["parent_line_id"])) == 1


# ---- 9.6.1 dash strip for matching only ----

def test_dashes_stripped_for_matching_original_kept(macola):
    row = _line(macola, "70000101")
    assert row["part_raw"] == "700001-01"
    assert row["part_original"] == "700001-01"
    assert _line(macola, "70000103")["path"] == "70000100 > 70000102 > 70000103"


def test_odd_part_formats_kept_as_text():
    df = syn.macola_query_result()
    df.loc[0, "component"] = "099002102X"
    df.loc[1, "component"] = "0990-02"
    m = load_macola_frame(df)
    assert m.lines.loc[0, "part"] == "099002102X"
    assert m.lines.loc[1, "part"] == "99002"  # all digits after the dash: zeros go like SAP's
    assert m.lines.loc[1, "part_original"] == "0990-02"


def test_missing_required_column():
    with pytest.raises(ValueError):
        load_macola_frame(syn.macola_query_result().drop(columns=["component"]))


# ---- 9.6.2 phantom rule + GRP signal ----

def test_phantom_signals(macola):
    assert _line(macola, "70000100")["phantom_signals"] == SIGNALS_BOTH
    assert _line(macola, "70000100")["is_phantom"]
    assert "prod_cat 099" in _line(macola, "70000100")["phantom_evidence"]
    assert _line(macola, "70000110")["phantom_signals"] == SIGNALS_GRP_ONLY
    assert _line(macola, "70000120")["phantom_signals"] == SIGNALS_RULE_ONLY
    sub = _line(macola, "70000102")
    assert sub["phantom_signals"] == "" and not sub["is_phantom"] and sub["has_children"]
    assert "subassembly" in sub["phantom_evidence"]
    assert not _line(macola, "70000130")["is_phantom"]


def test_rule_needs_components():
    df = syn.macola_query_result()
    leaf = df["component"] == "700001-30"
    df.loc[leaf, ["pur_or_mfg", "stocked_fg"]] = ["M", "N"]
    assert _line(load_macola_frame(df), "70000130")["phantom_signals"] == ""
    df.loc[leaf, "has_children"] = 1  # has a BOM in Macola even if nothing exploded
    assert _line(load_macola_frame(df), "70000130")["phantom_signals"] == SIGNALS_RULE_ONLY


def test_purchased_item_with_bom_noted():
    df = syn.macola_query_result()
    df.loc[df["component"] == "70000102", "pur_or_mfg"] = "P"
    assert "purchased item with a BOM" in _line(load_macola_frame(df), "70000102")["phantom_evidence"]


def test_without_rule_columns_warns():
    m = load_macola_frame(syn.macola_query_result().drop(columns=["pur_or_mfg", "stocked_fg"]))
    assert any("phantom rule" in w for w in m.warnings)
    assert _line(m, "70000120")["phantom_signals"] == ""


# ---- 9.6.3 / 9.6.4 inactive lines and as-of date ----

def test_inactive_lines_kept_with_reasons(macola):
    assert len(macola.lines) == len(syn.macola_query_result())
    reasons = dict(zip(macola.lines["part"], macola.lines["inactive_reason"]))
    assert reasons["70000160"].startswith("obsolete")
    assert reasons["70000165"].startswith("obsolete")
    assert reasons["70000166"] == "under inactive parent 70000165"
    assert reasons["70000175"].startswith("not yet effective")
    assert reasons["70000195"].startswith("ended 2026-06-01")
    assert reasons["70000196"] == ""
    assert macola.lines["is_inactive"].sum() == 5


def test_activity_agrees_with_query_active_path(macola):
    q = syn.macola_query_result()
    assert list(macola.lines["is_inactive"]) == list(q["active_path"] == 0)


def test_as_of_date_changes_activity():
    m = load_macola_frame(syn.macola_query_result(), as_of=dt.date(2026, 1, 1))
    assert m.as_of == dt.date(2026, 1, 1)
    assert not _line(m, "70000195")["is_inactive"]  # not ended yet
    assert _line(m, "70000196")["is_inactive"]  # not started yet
    assert any("re-judged" in w for w in m.warnings)
    m = load_macola_frame(syn.macola_query_result(), as_of="2099-06-01")
    assert not _line(m, "70000175")["is_inactive"]


def test_as_of_defaults_to_today_without_query_column():
    m = load_macola_frame(syn.macola_query_result().drop(columns=["as_of"]))
    assert m.as_of == dt.date.today()


def test_dates_as_text_from_csv(tmp_path):
    path = tmp_path / "q.csv"
    syn.macola_query_result().to_csv(path, index=False)
    import pandas as pd
    m = load_macola_frame(pd.read_csv(path, dtype=str, keep_default_na=False))
    assert m.warnings == []
    assert _line(m, "70000175")["start_date"] == dt.date(2099, 1, 1)
    assert m.lines["is_inactive"].sum() == 5


def test_active_path_disagreement_is_warned():
    df = syn.macola_query_result()
    df.loc[df["component"] == "70000160", "active_path"] = 1
    m = load_macola_frame(df)
    assert _line(m, "70000160")["is_inactive"]  # the tool's own check wins
    assert any("active_path differs" in w for w in m.warnings)


def test_active_same_component(macola):
    dup = macola.lines[macola.lines["part"] == "70000122"]
    assert list(dup["active_same_component"]) == [2, 2]
    assert _line(macola, "70000121")["active_same_component"] == 1
    assert _line(macola, "70000160")["active_same_component"] == 0
    assert str(dup.iloc[1]["start_date"]) == "2025-06-01"
