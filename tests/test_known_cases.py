"""Plan 9.4.3: the tool must catch the cases already found by hand (synthetic copies).

A case that waits for other work is xfail(strict=True): when that work merges
and the case passes, pytest reports XPASS as a failure, which is the signal to
drop the marker. See tests/fixtures/known_cases.py for each case's data.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import known_cases as kc  # noqa: E402
from bom_compare.macola_loader import load_macola_frame  # noqa: E402
from bom_compare.report import run_comparison  # noqa: E402
from bom_compare.sap_loader import load_sap_rawdata  # noqa: E402

WAITING_FOR = {
    "A": "package A (discovery integration) not merged yet",
    "B": "package B (Layer 2) not merged yet",
    "SAP rule": "sap_loader.py does not use the confirmed RawData phantom rule yet (laptop thread)",
}


def load(case_id):
    case = kc.BY_ID[case_id]
    macola = load_macola_frame(kc.macola_frame(case.macola), model=kc.MODEL)
    sap = load_sap_rawdata(kc.sap_frame(case.sap))
    return macola, sap, run_comparison(macola, sap)


def layer1_row(run, part):
    rows = run.side_by_side[run.side_by_side["Part"] == part]
    assert len(rows) == 1, f"{part} should be on exactly one Layer 1 row, found {len(rows)}"
    return rows.iloc[0]


def anomalies(run, part=None, type_contains=None):
    a = run.anomalies
    if part is not None:
        a = a[(a["Part"] == part) | a["Detail"].astype(str).str.contains(part, regex=False)]
    if type_contains is not None:
        words = [type_contains] if isinstance(type_contains, str) else type_contains
        text = (a["Type"] + " " + a["Detail"].astype(str)).str.lower()
        a = a[text.map(lambda t: any(w in t for w in words)).astype(bool)]
    return a


# ---------------------------------------------------------------- checks per case

def check_housings_13(macola, sap, run):
    rep = anomalies(run, type_contains="same group type repeated")
    assert any("13 phantoms" in d for d in rep["Detail"]), rep


def check_empty_phantom(macola, sap, run):
    assert len(anomalies(run, "70820000", "phantom with no components")) == 1


def check_empty_phantom_only(macola, sap, run):
    empty = anomalies(run, type_contains="phantom with no components")
    assert set(empty["Part"]) == {"70820000"}, empty


def check_phantom_linking(macola, sap, run):
    lines = sap.lines.set_index("part")
    parent_id = int(lines.loc["70820100", "line_id"])
    for comp in ("70020101", "70020102"):
        assert lines.loc[comp, "parent_line_id"] == parent_id
        assert lines.loc[comp, "level"] == 2
    assert lines.loc["70009003", "parent_line_id"] is None
    assert anomalies(run, type_contains="order path not resolved").empty


def check_empty_phantom_physical_part(macola, sap, run):
    # Layer 2 anomalies (package B); C wires them into the report's Anomalies sheet.
    from bom_compare.groups import EMPTY_PHYSICAL, group_anomalies

    found = pd.DataFrame(group_anomalies(macola.lines, sap.lines))
    physical = found[found["part"] == "70821000"]
    assert len(physical) == 1 and EMPTY_PHYSICAL in physical.iloc[0]["type"]
    assert physical.iloc[0]["severity"] == "High"
    housing = found[found["part"] == "70820000"]
    assert len(housing) == 1 and EMPTY_PHYSICAL not in housing.iloc[0]["type"]


def check_piston_subassembly(macola, sap, run):
    assert len(anomalies(run, "70030000", "group in one system, single part in the other")) == 1


def check_cylinder_head_grp(macola, sap, run):
    assert len(anomalies(run, "70040000", "group in one system, single part in the other")) == 1


def check_screw_number(macola, sap, run):
    assert layer1_row(run, "70050006")["Status"] == "Missing in SAP"
    assert layer1_row(run, "70050007")["Status"] == "Missing in Macola"


def check_screw_suggestion(macola, sap, run):
    from bom_compare.matching import MATCHED, run_layer2  # package B

    table = run_layer2(macola.lines, sap.lines).parts
    pair = table[(table["Macola part"] == "70050006") & (table["SAP part"] == "70050007")]
    assert len(pair) == 1, table
    assert pair.iloc[0]["Status"] != MATCHED  # never auto-accepted
    assert "suggest" in (str(pair.iloc[0]["Method"]) + str(pair.iloc[0]["Status"])).lower()


def check_same_contents_group(macola, sap, run):
    from bom_compare.groups import match_groups  # package B

    table = match_groups(macola.lines, sap.lines, None)
    row = table[(table["Macola number"].astype(str).str.replace("-", "") == "70050000")]
    assert len(row) == 1
    assert row.iloc[0]["Status"] == "Same contents, different number"


def check_oil_ga_l(macola, sap, run):
    row = layer1_row(run, "70060000")
    assert row["Status"] == "Converted match"
    assert row["Macola unit"] == "GA" and row["SAP unit"] == "L"


def check_dash_strip(macola, sap, run):
    assert layer1_row(run, "70807235")["Status"] == "Match"


def check_original_numbers_shown(macola, sap, run):
    values = {str(v) for v in layer1_row(run, "70807235").values}
    assert "708072-35" in values and "000000000070807235" in values


def check_overlapping_dates(macola, sap, run):
    found = anomalies(run, "70070001", ["overlap", "effective", "active twice", "same component"])
    found = found[~found["Type"].str.startswith("Duplicate line")]  # the old generic check doesn't count
    assert len(found) >= 1


def check_sap_part_inactive_in_macola(macola, sap, run):
    row = layer1_row(run, "70080000")
    text = f"{row['Status']} {row['Note']}".lower()
    flagged_in_layer1 = row["Status"] != "Match" and ("inactive" in text or "obsolete" in text)
    flagged_as_anomaly = not anomalies(run, "70080000", ["inactive in macola", "obsolete in macola"]).empty
    assert flagged_in_layer1 or flagged_as_anomaly


def check_inactive_not_compared(macola, sap, run):
    assert "70080001" in set(run.all_lines["Part (matching key)"])
    assert "70080001" not in set(run.side_by_side["Part"])


def check_grp_rule_disagree(macola, sap, run):
    assert not anomalies(run, "70090000", ["disagree", "grp signal", "phantom rule"]).empty


CHECKS = {name[len("check_"):]: fn for name, fn in globals().items() if name.startswith("check_")}


def _params():
    for case in kc.CASES:
        marks = []
        if case.needs:
            marks.append(pytest.mark.xfail(strict=True, reason=WAITING_FOR[case.needs]))
        yield pytest.param(case.id, marks=marks, id=case.id)


@pytest.mark.parametrize("case_id", list(_params()))
def test_known_case(case_id):
    CHECKS[case_id](*load(case_id))


def test_every_case_has_a_check():
    assert set(CHECKS) == set(kc.BY_ID)


def test_no_line_dropped_in_any_case(tmp_path):
    """9.4.4 on every known case, through the independent workbook check."""
    from bom_compare.report import write_workbook
    from bom_compare.validation import check_workbook_lines

    for case in kc.CASES:
        macola, sap, run = load(case.id)
        path = write_workbook(run, tmp_path / f"{case.id}.xlsx")
        res = check_workbook_lines(path, macola, sap)
        assert res.ok, (case.id, res.checks)
