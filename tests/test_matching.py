import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import layer2_boms as l2  # noqa: E402
from bom_compare import groups as G  # noqa: E402
from bom_compare import matching as M  # noqa: E402
from bom_compare.matching import PART_MATCH_COLUMNS, desc_similarity, match_parts, run_layer2  # noqa: E402


def _row(t, m=None, s=None):
    hit = t
    if m is not None:
        hit = hit[hit["Macola part"] == m]
    if s is not None:
        hit = hit[hit["SAP part"] == s]
    assert len(hit) == 1, hit
    return hit.iloc[0]


def test_contract_columns():
    t = match_parts(l2.macola_lines(), l2.sap_lines())
    assert list(t.columns)[:6] == ["Macola part", "SAP part", "Method", "Confidence", "Status", "Detail"]
    assert list(t.columns) == PART_MATCH_COLUMNS


def test_every_macola_part_once_every_sap_part_present():
    mac, sap = l2.macola_lines(), l2.sap_lines()
    t = run_layer2(mac, sap).parts
    assert sorted(t.loc[t["Macola part"] != "", "Macola part"]) == sorted(set(mac["part"]))
    assert set(sap["part"]) <= set(t["SAP part"])


def test_exact_first_with_numbers_as_given():
    mac = l2.build_lines([(1, "7000010", "X", 1, "EA", False)], "Macola", raw={"7000010": "70000-10"})
    sap = l2.build_lines([(1, "7000010", "X", 1, "PC", False)], "SAP", raw={"7000010": "0007000010"})
    r = _row(match_parts(mac, sap), m="7000010")
    assert (r["Method"], r["Status"]) == (M.EXACT, M.MATCHED)
    assert (r["Macola number as given"], r["SAP number as given"]) == ("70000-10", "0007000010")
    assert "dashes" in r["Detail"]


def test_crossref_beats_mapping_and_suggestion():
    mac, sap = l2.macola_lines(), l2.sap_lines()
    res = run_layer2(mac, sap, crossref=[("70000803", "70000804")],
                     mapping=[("70000803", "70000951")])
    r = _row(res.parts, m="70000803", s="70000804")
    assert (r["Method"], r["Status"]) == (M.CROSSREF, M.MATCHED)
    # the mapping claim disagrees with the confirmed cross-reference: a finding
    c = _row(res.parts, m="70000803", s="70000951")
    assert c["Status"] == M.MAPPING_CONFLICT
    # and the group is now identical
    g = res.groups
    assert g.loc[g["Macola number"] == "70000800", "Status"].item() == G.SAME_CONTENTS


def test_crossref_accepts_dashes_and_zeros():
    mac = l2.build_lines([(1, "71", "A", 1, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "81", "B", 1, "PC", False)], "SAP")
    r = _row(match_parts(mac, sap, crossref=[("7-1", "000081")]), m="71")
    assert r["SAP part"] == "81" and r["Status"] == M.MATCHED


def test_crossref_conflict_when_part_already_exact():
    mac = l2.build_lines([(1, "71", "A", 1, "EA", False), (1, "72", "B", 1, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "71", "A", 1, "PC", False)], "SAP")
    t = match_parts(mac, sap, crossref=[("72", "71")])
    assert M.CROSSREF_CONFLICT in set(t["Status"])
    assert _row(t, m="72", s="")["Status"] in (M.CROSSREF_CONFLICT, M.ONLY_MACOLA)


def test_mapping_consistent_claim_is_proposed_not_matched():
    mac, sap = l2.macola_lines(), l2.sap_lines()
    res = run_layer2(mac, sap, mapping=[("70000803", "70000804")])
    r = _row(res.parts, m="70000803")
    assert (r["SAP part"], r["Method"], r["Status"]) == ("70000804", M.MAPPING, M.PROPOSED)
    # not applied: group still differs
    g = res.groups
    assert g.loc[g["Macola number"] == "70000800", "Status"].item() == G.CONTENT_DIFFERS


@pytest.mark.parametrize("claim,why", [
    (("70000803", "70000951"), "not in matching groups"),   # nameplate group, qty 1 vs 3
    (("70000803", "99999999"), "not on this SAP BOM"),
    (("70000101", "70000804"), "is matched to 70000101"),   # Macola part already exact
    (("70000900", "70000102"), "already matched"),          # SAP part already exact
])
def test_mapping_conflicts_are_findings(claim, why):
    res = run_layer2(l2.macola_lines(), l2.sap_lines(), mapping=[claim])
    c = res.parts[(res.parts["Method"] == M.MAPPING)]
    assert len(c) == 1
    assert c.iloc[0]["Status"] == M.MAPPING_CONFLICT
    assert why in c.iloc[0]["Detail"]


def test_mapping_qty_conflict():
    mac = l2.build_lines([(1, "71", "A", 2, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "81", "B", 3, "PC", False)], "SAP")
    r = _row(match_parts(mac, sap, mapping=[("71", "81")]), m="71")
    assert r["Status"] == M.MAPPING_CONFLICT and "quantity/unit differ" in r["Detail"]


def test_suggestion_in_matched_group_never_auto_accepted():
    res = run_layer2(l2.macola_lines(), l2.sap_lines())
    r = _row(res.parts, m="70000803")
    assert (r["SAP part"], r["Method"], r["Status"], r["Confidence"]) == (
        "70000804", M.SUGGESTION, M.SUGGESTED, "High")
    assert "70000800" in r["Detail"] and "70800800" in r["Detail"]
    assert M.MATCHED != r["Status"]


def test_no_suggestion_outside_matched_groups():
    # same qty/unit/description but top-level, no group pair -> no suggestion
    mac = l2.build_lines([(1, "71", "SCREW M8", 1, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "81", "Screw M8", 1, "PC", False)], "SAP")
    t = run_layer2(mac, sap).parts
    assert set(t["Status"]) == {M.ONLY_MACOLA, M.ONLY_SAP}


def test_suggestion_needs_some_evidence():
    mac = l2.build_lines([(1, "71", "GRP", 1, "EA", True), (2, "72", "X", 1, "EA", False),
                          (2, "73", "HOUSING", 1, "EA", False)], "Macola")
    sap = l2.build_lines([(1, "71", "G", 1, "PC", True), (2, "72", "X", 1, "PC", False),
                          (2, "83", "Gasket", 5, "PC", False)], "SAP")
    t = run_layer2(mac, sap).parts
    assert M.SUGGESTED not in set(t["Status"])


def test_desc_similarity():
    assert desc_similarity("SCREW,M8X16-10.9", "Screw M8x16-10.9") == 1.0
    assert desc_similarity("", "x") == 0.0
    assert desc_similarity("HOUSING", "GASKET") < 0.5


def test_overrides_object_uses_confirmed_rows_only():
    from bom_compare.overrides import Overrides
    ov = Overrides()
    ov.crossref = pd.DataFrame([
        {"Macola part": "70000803", "SAP part": "70000804", "Confirmed": "", "Source": "", "Note": ""},
    ])
    t = run_layer2(l2.macola_lines(), l2.sap_lines(), crossref=ov).parts
    assert _row(t, m="70000803")["Status"] == M.SUGGESTED
    ov.crossref.loc[0, "Confirmed"] = "Y"
    t = run_layer2(l2.macola_lines(), l2.sap_lines(), crossref=ov).parts
    assert _row(t, m="70000803")["Status"] == M.MATCHED


def test_runs_on_loader_output(macola, sap):
    """Smoke test on the scaffold's synthetic loader output (both loaders)."""
    from bom_compare.groups import group_anomalies
    m = macola.lines if hasattr(macola, "lines") else macola
    s = sap.lines if hasattr(sap, "lines") else sap
    res = run_layer2(m, s)
    assert not res.groups.empty and not res.parts.empty
    assert set(m["part"]) <= set(res.parts["Macola part"])
    group_anomalies(m, s)
