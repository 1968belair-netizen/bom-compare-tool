def _types(run, part=None):
    a = run.anomalies
    if part:
        a = a[a["Part"] == part]
    return set(a["Type"])


def test_phantom_with_no_components(run):
    assert "Phantom with no components" in _types(run, "70800200")


def test_qty_zero(run):
    assert "Quantity 0" in _types(run, "70000160")


def test_replaced_by(run):
    assert "'REPLACED BY' item" in _types(run, "70000161")


def test_duplicate_line(run):
    assert "Duplicate line in one group" in _types(run, "70000122")


def test_repeated_housings(run):
    a = run.anomalies[run.anomalies["Type"] == "Same group type repeated"]
    assert len(a) == 1
    assert a.iloc[0]["Source"] == "SAP" and "4 phantoms" in a.iloc[0]["Detail"]


def test_group_vs_single_part(run):
    a = run.anomalies[run.anomalies["Type"] == "Group in one system, single part in the other"]
    assert set(a["Part"]) == {"70000102", "70000110"}


def test_no_false_duplicates_or_mixed_units(run):
    dup = run.anomalies[run.anomalies["Type"] == "Duplicate line in one group"]
    assert list(dup["Part"]) == ["70000122"]
    assert "Same part in different units" not in _types(run)


def test_inactive_line_anomaly(sap):
    import synthetic_boms as syn
    from bom_compare import macola_loader
    from bom_compare.report import run_comparison
    cmap = dict(macola_loader.MACOLA_COLUMNS, obsolete="obsolete")
    m = macola_loader.load_macola_frame(syn.macola_query_result(), column_map=cmap)
    run = run_comparison(m, sap)
    assert "Obsolete / inactive line (kept)" in _types(run, "70000160")
    assert (run.all_lines["Inactive"] == "Yes").sum() == 1
