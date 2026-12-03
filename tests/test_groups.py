import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import layer2_boms as l2  # noqa: E402
from bom_compare import groups as G  # noqa: E402
from bom_compare.groups import GROUP_MAP_COLUMNS, match_groups, match_groups_detailed  # noqa: E402


@pytest.fixture
def table():
    return match_groups(l2.macola_lines(), l2.sap_lines())


def _status(table, m, s):
    hit = table[(table["Macola number"] == m) & (table["SAP number"] == s)]
    assert len(hit) == 1, f"{m!r}/{s!r} rows: {len(hit)}\n{table[['Macola number', 'SAP number', 'Status']]}"
    return hit.iloc[0]


def test_contract_columns(table):
    assert list(table.columns) == GROUP_MAP_COLUMNS


@pytest.mark.parametrize("pair,status", sorted(l2.EXPECTED_GROUP_STATUS.items()))
def test_each_status(table, pair, status):
    assert _status(table, *pair)["Status"] == status


def test_all_six_statuses_covered(table):
    for st in (G.MATCH, G.SAME_CONTENTS, G.COMBINED, G.SPLIT, G.TYPE_DIFFERS, G.CONTENT_DIFFERS):
        assert st in set(table["Status"])


def test_every_group_exactly_once():
    mac, sap = l2.macola_lines(), l2.sap_lines()
    res = match_groups_detailed(mac, sap)
    t = res.table
    for side, groups in (("Macola", res.macola_groups), ("SAP", res.sap_groups)):
        listed = [n for cell in t[f"{side} number"] for n in cell.split("; ") if n]
        # single lines named on Type differs rows are not groups on that side
        listed = [n for n in listed if n in {g.number for g in groups.values()}]
        assert Counter(listed) == Counter(g.number for g in groups.values())


def test_severity(table):
    assert set(table.loc[table["Status"] == G.MATCH, "Severity"]) == {""}
    assert set(table.loc[table["Status"] != G.MATCH, "Severity"]) == {"Review"}  # no physical empties here


def test_type_details(table):
    r = _status(table, "70000110", "70000110")
    assert (r["Macola type"], r["SAP type"]) == ("Phantom", "Single part")
    r = _status(table, "70000700", "70000700")
    assert (r["Macola type"], r["SAP type"]) == ("Subassembly", "Phantom")
    assert "Contents are the same" in r["Detail"]


def test_content_differs_detail(table):
    assert "70000202 PC qty 4 vs 3" in _status(table, "70000200", "70000200")["Detail"]
    d = _status(table, "70000800", "70800800")["Detail"]
    assert "70000803 PC only in Macola" in d and "70000804 PC only in SAP" in d


def test_empty_phantom(table):
    r = _status(table, "", "70800990")
    assert r["SAP type"] == "Phantom, no components"
    assert "Empty housing / assembly phantom" in r["Detail"]
    assert r["Severity"] == "Review"


@pytest.mark.parametrize("desc,kind", [
    ("Nameplate", G.EMPTY_PHYSICAL), ("NAME PLATE 4HTE", G.EMPTY_PHYSICAL),
    ("Valve service", G.EMPTY_PHYSICAL), ("Label warning", G.EMPTY_PHYSICAL),
    ("Paint top coat", G.EMPTY_PHYSICAL), ("Primer", G.EMPTY_PHYSICAL),
    ("Housing TST D34", G.EMPTY_ASSEMBLY), ("Housing valve plate", G.EMPTY_ASSEMBLY),
    ("Piston compl.", G.EMPTY_ASSEMBLY), ("GRP,CYL HEAD", G.EMPTY_ASSEMBLY),
    ("Eccentric shaft", G.EMPTY_OTHER), ("", G.EMPTY_OTHER),
])
def test_classify_empty_phantom(desc, kind):
    assert G.classify_empty_phantom(desc) == kind


def test_group_anomalies_physical_high_housing_review():
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)], "Macola")
    sap = l2.build_lines([
        (1, "81", "Nameplate", 1, "PC", True),
        (1, "82", "Housing TST-200", 1, "PC", True),
        (1, "83", "Eccentric shaft", 1, "PC", True),
        (1, "84", "Paint top coat", 1, "PC", True), (2, "85", "Paint", 1, "PC", False),
    ], "SAP")
    found = {a["part"]: (a["type"], a["severity"]) for a in G.group_anomalies(mac, sap)}
    assert found == {
        "81": (G.EMPTY_PHYSICAL, "High"),
        "82": (G.EMPTY_ASSEMBLY, "Review"),
        "83": (G.EMPTY_OTHER, "Review"),
    }  # 84 has a component: not empty
    a = G.group_anomalies(mac, sap)[0]
    assert set(a) == {"source", "type", "severity", "part", "description", "line_id", "detail"}


def test_group_map_row_high_for_empty_physical_phantom():
    mac = l2.build_lines([(1, "81", "GRP,NAMEPLATE", 1, "EA", True), (2, "82", "NAMEPLATE", 1, "EA", False)],
                         "Macola")
    sap = l2.build_lines([(1, "81", "Nameplate", 1, "PC", True)], "SAP")
    r = match_groups(mac, sap).iloc[0]
    assert (r["Status"], r["Severity"], r["SAP type"]) == (G.CONTENT_DIFFERS, "High", G.TYPE_EMPTY_PHANTOM)


def test_empty_phantom_on_both_sides_same_number_matches():
    mac = l2.build_lines([(1, "70800990", "GRP,EMPTY", 1, "EA", True)], "Macola")
    sap = l2.build_lines([(1, "70800990", "Empty", 1, "PC", True)], "SAP")
    t = match_groups(mac, sap)
    assert list(t["Status"]) == [G.MATCH]


def test_confirmed_crossref_turns_similar_into_same_contents():
    import pandas as pd
    mac, sap = l2.macola_lines(), l2.sap_lines()
    parts = pd.DataFrame({"Macola part": ["70000803"], "SAP part": ["70000804"], "Status": ["Matched"]})
    # exact matches must be listed too when a frame is given
    both = sorted(set(mac["part"]) & set(sap["part"]))
    parts = pd.concat([parts, pd.DataFrame({"Macola part": both, "SAP part": both, "Status": "Matched"})])
    t = match_groups(mac, sap, parts)
    assert _status(t, "70000800", "70800800")["Status"] == G.SAME_CONTENTS


def test_qty_per_one_group_not_per_model():
    # group used twice per model; SAP-style extended quantities
    mac = l2.build_lines([(1, "71", "GRP", 2, "EA", True), (2, "72", "X", 3, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "71", "G", 2, "PC", True), (2, "72", "X", 3, "PC", False)], "SAP")
    assert match_groups(mac, sap)["Status"].tolist() == [G.MATCH]
    res = match_groups_detailed(mac, sap)
    assert res.macola_groups["71"].contents == Counter({("72", "PC"): 3.0})


def test_inactive_lines_left_out_and_noted():
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False),
                          (2, "73", "OLD", 1, "EA", False)], "Macola", inactive={"73"})
    sap = l2.build_lines([(1, "71", "G", 1, "PC", True), (2, "72", "X", 1, "PC", False)], "SAP")
    r = match_groups(mac, sap).iloc[0]
    assert r["Status"] == G.MATCH
    assert "1 inactive line(s) left out" in r["Detail"]


def test_dash_number_shown_as_given():
    mac = l2.build_lines([(1, "7000010", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)],
                         "Macola", raw={"7000010": "70000-10"})
    sap = l2.build_lines([(1, "7000010", "G", 1, "PC", True), (2, "72", "X", 1, "PC", False)], "SAP")
    r = match_groups(mac, sap).iloc[0]
    assert (r["Macola number"], r["SAP number"], r["Status"]) == ("70000-10", "7000010", G.MATCH)


def test_repeated_group_noted_once():
    tree = [(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False),
            (1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)]
    mac = l2.build_lines(tree, "Macola")
    sap = l2.build_lines([(1, "71", "G", 1, "PC", True), (2, "72", "X", 1, "PC", False)], "SAP")
    t = match_groups(mac, sap)
    assert len(t) == 1 and "appears 2 times" in t.iloc[0]["Detail"]


def test_unit_change_across_phantom_high_and_not_converted():
    sap = l2.build_lines([
        (1, "81", "Top coat", 0.328, "KG", True), (2, "82", "Paint green", 1, "GAL", False),
        (1, "83", "Oil phantom", 1, "PC", True), (2, "84", "Oil POE", 2.6, "L", False),
        (1, "85", "Screw set", 1, "EA", True), (2, "86", "Screw", 4, "PC", False),
        (1, "87", "Paint group", 1, "KG", True), (2, "88", "Paint", 0.5, "KG", False),
    ], "SAP")
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)], "Macola")
    found = [a for a in G.group_anomalies(mac, sap) if a["type"] == G.UNIT_CHANGE]
    assert [a["part"] for a in found] == ["82"]  # PC->L counted phantom, EA/PC, KG/KG not flagged
    a = found[0]
    assert a["severity"] == "High"
    assert "0.328 KG" in a["detail"] and "1 GAL" in a["detail"]
    assert "Unit mismatch – review" in a["detail"]
    assert G.UNIT_MISMATCH_REVIEW == __import__("bom_compare.compare", fromlist=["x"]).UNIT_MISMATCH
    assert list(G.unit_change_lines(sap)) == [2]


def test_empty_wrapper_phantom_is_high_and_names_the_part():
    # laptop finding: empty 'Eccentric shaft' phantom; the shaft itself sits only in another housing
    sap = l2.build_lines([
        (1, "30909163", "Eccentric shaft", 1, "PC", True),
        (1, "30909200", "Housing TST-200", 1, "PC", True),
        (2, "30111860", "Eccentric shaft", 1, "PC", False),
        (1, "30909300", "Crankcase heater", 1, "PC", True),
    ], "SAP")
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)], "Macola")
    found = {a["part"]: a for a in G.group_anomalies(mac, sap)}
    a = found["30909163"]
    assert (a["type"], a["severity"]) == (G.EMPTY_PHYSICAL, "High")
    assert "30111860" in a["detail"] and "missing" in a["detail"]
    # where the twin sits (jacob, B3 addition): parent phantom, path, input row
    assert "under phantom 30909200 'Housing TST-200'" in a["detail"]
    assert "path 30909200 > 30111860" in a["detail"] and "input row 3" in a["detail"]
    assert found["30909300"]["type"] == G.EMPTY_OTHER  # no physical twin, no keyword
    t = match_groups(mac, sap)
    r = t[t["SAP number"] == "30909163"].iloc[0]
    assert r["Severity"] == "High" and "30111860" in r["Detail"]


def test_twin_location_direct_and_order_path():
    sap = l2.build_lines([
        (1, "30909163", "Eccentric shaft", 1, "PC", True),
        (1, "30111860", "Eccentric shaft", 1, "PC", False),
    ], "SAP")
    sap["order_path"] = ["7", ""]
    sap.loc[1, "order_path"] = "12"
    kind, twin = G.empty_phantom_kind("Eccentric shaft", "30909163", G.physical_parts_by_description(sap))
    assert kind == G.EMPTY_PHYSICAL
    assert twin == "30111860 (direct on the order, path 30111860, input row 2, Order path 12)"


def test_empty_wrapper_twin_found_under_other_model_phantom():
    """Laptop rerun 2026-12-03: the shaft twin sits only under other-model housings, which are left
    out of Layer 2; the twin lookup still searches every SAP line, so the empty shaft stays High."""
    sap_all = l2.build_lines([
        (1, "30909163", "Eccentric shaft", 1, "PC", True),
        (1, "30909200", "Housing 4FTEU-30L", 1, "PC", True),
        (2, "30111860", "Eccentric shaft", 1, "PC", False),
    ], "SAP")
    sap_l2 = sap_all[sap_all["part"] == "30909163"]  # what the pipeline compares
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False)], "Macola")
    assert G.group_anomalies(mac, sap_l2)[0]["type"] == G.EMPTY_OTHER  # the regression
    a = G.group_anomalies(mac, sap_l2, sap_all_lines=sap_all)[0]
    assert (a["type"], a["severity"]) == (G.EMPTY_PHYSICAL, "High") and "30111860" in a["detail"]
    t = match_groups_detailed(mac, sap_l2, sap_all_lines=sap_all).table
    assert t[t["SAP number"] == "30909163"].iloc[0]["Severity"] == "High"


def test_other_model_contents_match_needs_half_the_parts():
    """Check for the 4FTEU-30L housings: below SIMILAR_MIN (50% of the larger group's parts) no row."""
    from bom_compare.order_issues import OtherModelPhantom
    mac = l2.build_lines([(1, "71", "GRP,HSG", 1, "EA", True), (2, "A", "a", 1, "EA", False),
                          (2, "B", "b", 1, "EA", False), (2, "C", "c", 1, "EA", False),
                          (2, "D", "d", 1, "EA", False)], "Macola")

    def run(shared):
        rows = [(1, "90", "Housing 4FTEU-30L", 1, "PC", True)]
        rows += [(2, p, p, 1, "PC", False) for p in ["A", "B", "C", "D"][:shared]]
        rows += [(2, f"X{i}", "x", 1, "PC", False) for i in range(4 - shared)]
        sap = l2.build_lines(rows, "SAP")
        ph = [OtherModelPhantom(1, "90", "90", "Housing 4FTEU-30L", "4FTEU-30L", set(sap["line_id"]))]
        return G.other_model_group_matches(mac, sap, ph)[0]

    assert run(1) == []  # 25% shared: different housing, no finding
    assert len(run(2)) == 1  # 50%: reported
