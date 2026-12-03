import synthetic_boms as syn


def _types(run, part=None):
    a = run.anomalies
    if part:
        a = a[a["Part"] == part]
    return set(a["Type"])


def test_phantom_with_no_components(run):
    assert "Phantom with no components" in _types(run, "70800200")


def test_qty_zero(run):
    assert "Quantity 0" in _types(run, "70000160")  # inactive lines still get anomaly checks


def test_replaced_by(run):
    assert "'REPLACED BY' item" in _types(run, "70000161")


def test_overlapping_effective_dates(run):
    a = run.anomalies[run.anomalies["Type"] == "Same component active twice (overlapping dates)"]
    assert list(a["Part"]) == ["70000122"]
    assert "2024-01-15, 2025-06-01" in a.iloc[0]["Detail"]


def test_plain_duplicate_without_dates():
    import pandas as pd
    from bom_compare.anomalies import duplicate_lines
    from bom_compare.macola_loader import load_macola_frame
    df = syn.macola_query_result()
    df["effectivity_dt"] = None
    a = duplicate_lines(load_macola_frame(df).lines)
    assert [x["type"] for x in a] == ["Duplicate line in one group"]
    assert isinstance(df, pd.DataFrame)


def test_inactive_duplicate_is_not_an_overlap():
    from bom_compare.anomalies import duplicate_lines
    from bom_compare.macola_loader import load_macola_frame
    df = syn.macola_query_result()
    df.loc[df.index[df["component"] == "70000122"][0], "obsolete_dt"] = "2025-06-01"
    assert duplicate_lines(load_macola_frame(df).lines) == []


def test_phantom_signals_disagree(run):
    a = run.anomalies[run.anomalies["Type"] == "Phantom signals disagree"]
    assert set(a["Part"]) == {"70000110", "70000120"}
    assert a["Source"].eq("Macola").all()


def test_repeated_housings(run):
    a = run.anomalies[run.anomalies["Type"] == "Same group type repeated"]
    assert len(a) == 1
    assert a.iloc[0]["Source"] == "SAP" and "4 phantoms" in a.iloc[0]["Detail"]


def test_group_vs_single_part(run):
    a = run.anomalies[run.anomalies["Type"] == "Group in one system, single part in the other"]
    assert set(a["Part"]) == {"70000102", "70000110"}


def test_no_false_duplicates_or_mixed_units(run):
    dup = run.anomalies[run.anomalies["Type"].isin(
        ["Duplicate line in one group", "Same component active twice (overlapping dates)"])]
    assert list(dup["Part"]) == ["70000122"]
    assert "Same part in different units" not in _types(run)


def test_inactive_line_anomaly(run):
    a = run.anomalies[run.anomalies["Type"] == "Obsolete / inactive line (kept)"]
    assert set(a["Part"]) == {"70000160", "70000165", "70000175", "70000195"}  # not 70000166 (parent)
    assert "not yet effective" in a[a["Part"] == "70000175"].iloc[0]["Detail"]
    assert (run.all_lines["Inactive"] == "Yes").sum() == 5


def test_line_unit_differs_from_item_unit():
    from bom_compare.anomalies import line_unit_differs
    from bom_compare.macola_loader import load_macola_frame
    df = syn.macola_query_result()
    df.loc[df["component"] == "70000140", "item_uom"] = "L"
    m = load_macola_frame(df)
    row = m.lines[m.lines["part"] == "70000140"].iloc[0]
    assert (row["unit"], row["item_unit"]) == ("GA", "L")
    a = line_unit_differs(m.lines)
    assert [x["part"] for x in a] == ["70000140"]
    assert any("unit differs" in w for w in m.warnings)


def test_no_unit_anomaly_on_clean_data(run):
    assert "Line unit differs from item unit" not in _types(run)
