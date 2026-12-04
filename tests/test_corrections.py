"""Corrections workbook (jacob 2026-12-04): root causes in order a-h, every difference explained exactly once.

Synthetic fixture tests/fixtures/reman_groups.py (the 4PE-12 structure: reman groups without selection rules
added by one change, a packaging group, a label pair, an other-model phantom and one real quantity difference).
"""

from openpyxl import load_workbook

import cs12_boms as c
import reman_groups as rg
import synthetic_boms as syn
from bom_compare import corrections, order_issues
from bom_compare.compare import CONVERTED_MATCH, MATCH
from bom_compare.cs12_loader import load_cs12_rows
from bom_compare.pipeline import RunOptions, run_full


def _files(tmp_path, rows=None, tree=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    sap = c.write(tmp_path / "SYN_CS12_2026-12-04.xlsx", rows or rg.sap_rows())
    mac = tmp_path / "mac.csv"
    syn.macola_query_result(model=rg.MODEL, tree=tree or rg.MACOLA_TREE).to_csv(mac, index=False)
    return sap, mac


def _run(tmp_path, **kw):
    sap, mac = _files(tmp_path)
    kw.setdefault("out", tmp_path / "out")
    return run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, **kw))


def test_corrections_in_expected_order(tmp_path):
    corr = _run(tmp_path, output="corrections").corrections
    got = [(x.cause, x.key, x.clears) for x in corr.corrections]
    assert got == [
        (corrections.NO_RULE, f"NO-RULE:CHANGE:{rg.CHANGE}", 16),  # 5 reman groups: 14 part lines + 2 qty rows
        (corrections.RENUMBERED, f"RENUM:{rg.LABEL_M}:{rg.LABEL_S}", 2),
        (corrections.PACKAGING, "PACKAGING", 2),
        (corrections.NO_RULE, "OTHER-MODEL:80008000", 1),
    ]
    assert [(x.cause, x.key) for x in corr.remaining] == [(corrections.REMAINING, "QTY:80003000")]
    assert [x.number for x in corr.rows] == [1, 2, 3, 4, 5]
    assert corr.sentence == "4 corrections explain 21 of 22 differences; 1 difference remains for review."
    first = corr.corrections[0]
    assert "items 2390–2430" in first.what and rg.CHANGE in first.what and "OD column" in first.what
    assert first.severity == "High"
    assert "object dependency" not in first.why and "phantom" not in first.why  # plain words in Why


def test_every_difference_explained_exactly_once(tmp_path):
    res = _run(tmp_path, output="corrections")
    run, corr = res.run, res.corrections
    l1 = [run.side_by_side, run.packaging]
    diffs = sum(int((~t["Status"].isin([MATCH, CONVERTED_MATCH])).sum()) for t in l1)
    group_part_lines = sum(1 for x in corr.rows for i in x.ids if i[0] == "SAP")
    assert corr.total == diffs + group_part_lines
    ids = [i for x in corr.rows for i in x.ids]
    assert len(ids) == len(set(ids)) == corr.total
    assert corr.explained + sum(x.clears for x in corr.remaining) == corr.total
    # each part line under the reman groups is evidence of correction 1 only
    lines_under = {lid for p in run.other_model if p.change == rg.CHANGE for lid in p.line_ids}
    sap_ids = {i[1] for i in corr.corrections[0].ids if i[0] == "SAP"}
    assert sap_ids and sap_ids <= lines_under


def test_corrections_workbook_layout(tmp_path):
    res = _run(tmp_path, output="corrections")
    path = res.corrections_path
    assert path == res.path and path.name == f"{rg.MODEL}_CORRECTIONS_{path.name.split('_')[-1]}"
    assert res.details_path is None
    assert sorted(x.name for x in path.parent.iterdir()) == [path.name]  # Corrections only
    wb = load_workbook(path)
    assert wb.sheetnames == ["Corrections", "Evidence"]
    ws = wb["Corrections"]
    cells = [[v for v in r] for r in ws.iter_rows(values_only=True)]
    top = {r[0]: r[1] for r in cells[2:8] if r[0]}
    assert top["Model"] == rg.MODEL and top["SAP material"] == rg.MATERIAL and top["Tool version"]
    assert any(r[0] == res.corrections.sentence for r in cells)
    h = next(i for i, r in enumerate(cells) if r[0] == "#")
    assert list(cells[h][:8]) == corrections.COLUMNS
    assert cells[h + 1][3] == 16 and cells[h + 1][5] == "Open"
    assert any(r[0] == corrections.REMAINING_TITLE for r in cells)
    last = [r for r in cells if any(v not in (None, "") for v in r)][-1]
    assert last[1].endswith("parts match.") and str(res.corrections.matched) in last[1]
    ev = [r for r in wb["Evidence"].iter_rows(min_row=4, values_only=True) if r[0] is not None]
    assert len(ev) == res.corrections.total
    assert {r[0] for r in ev} == {1, 2, 3, 4, 5}
    assert any(r[8] == rg.CHANGE for r in ev if r[0] == 1)  # change number on the evidence


def test_corrections_plus_details(tmp_path):
    res = _run(tmp_path, output="both", out=tmp_path / "r.xlsx")
    assert res.path == res.details_path == tmp_path / "r.xlsx"
    assert "Summary" in load_workbook(res.path, read_only=True).sheetnames  # today's report, unchanged
    assert res.corrections_path.parent == tmp_path and res.corrections_path.is_file()


def test_status_read_back_from_previous_corrections(tmp_path):
    first = _run(tmp_path / "1", output="corrections").corrections_path
    wb = load_workbook(first)
    ws = wb["Corrections"]
    for row in ws.iter_rows():
        if row[7].value == "PACKAGING":
            row[5].value, row[6].value = "Not an issue", "SAP keeps packaging apart"
        if row[7].value == "QTY:80003000":
            row[5].value = "Done"
    ws.append([99, "Old correction", "", 1, "High", "Done", "fixed in PR3", "QTY:GONE"])
    wb.save(first)
    corr = _run(tmp_path / "2", output="corrections", previous_report=first).corrections
    by_key = {x.key: x for x in corr.rows}
    assert by_key["PACKAGING"].status == "Not an issue" and by_key["PACKAGING"].notes == "SAP keeps packaging apart"
    assert by_key["QTY:80003000"].status == "Done"
    assert by_key[f"NO-RULE:CHANGE:{rg.CHANGE}"].status == "Open"
    gone = by_key["QTY:GONE"]
    assert gone.what.startswith(corrections.NO_LONGER_FOUND) and gone.status == "Done" and gone.clears == 0


def test_sentence_wording():
    assert corrections.sentence(5, 103, 111) == "5 corrections explain 103 of 111 differences; " \
                                                "8 differences remain for review."
    assert corrections.sentence(1, 1, 1) == "1 correction explains 1 of 1 difference; none remain."
    assert corrections.sentence(0, 0, 0, 12) == "No differences: all 12 parts match."


# ---- false positive from the v0.9.6 rerun (jacob 2026-12-04): 34362021 'Motor fixing 4VC-10.2,4PC-10.2,4NC-20.'

def _with_motor_fixing(chg=rg.LATER_CHANGE, vfrom=rg.LATER_DATE):
    items = rg.items() + [
        c.item(1, "0100", "34362021", "Motor fixing 7VC-10.2,7PC-10.2,7NC-20.", phantom=True, chg=chg, vfrom=vfrom),
        c.item(2, "0010", "38016610", "Screw", qty=4, chg=chg, vfrom=vfrom),
    ]
    return c.rows(rg.MATERIAL, rg.MATERIAL_DESC, items)


def _found(rows, macola_parts=None):
    bom = load_cs12_rows(*c.split(rows))
    macola = list(syn.macola_query_result(model=rg.MODEL, tree=rg.MACOLA_TREE)["desc_1"])
    return {p.number for p in order_issues.find_other_model_phantoms(
        bom.lines, order_issues.own_models(rg.MODEL), items=bom.items, macola_descriptions=macola,
        master_bom=True, macola_parts=macola_parts)}


def test_group_on_macola_bom_is_never_other_model(tmp_path):
    rows = _with_motor_fixing()
    assert "34362021" in _found(rows)  # names only other models: flagged without the Macola check
    assert "34362021" not in _found(rows, macola_parts={"34362021"})
    # end to end: Macola has the same group (dashes in Macola), so it is compared normally
    tree = rg.MACOLA_TREE + [(1, "343620-21", "GRP,MOTOR FIXING", "", 1, "EA", {"pur_or_mfg": "M",
                                                                                "stocked_fg": "N"}),
                             (2, "380166-10", "SCREW", "", 4, "EA", {})]
    sap, mac = _files(tmp_path, rows=rows, tree=tree)
    res = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o"))
    assert "34362021" not in {p.part for p in res.run.other_model}
    l1 = res.run.side_by_side
    assert l1.loc[l1["Part"] == "38016610", "Status"].tolist() == [MATCH]


def test_group_from_original_load_is_not_flagged():
    # same group, but from the original load (earliest change and date on the BOM): compared normally
    assert "34362021" not in _found(_with_motor_fixing(chg="500000000001", vfrom=c.D(2026, 7, 1)))
    # the groups added later without rules are still found
    assert {"300009966", "300009967", "300009968"} <= _found(_with_motor_fixing())
    assert order_issues.base_load_change({1: ("A", "07/01/2026", False), 2: ("B", "08/01/2026", False)}) == "A"
    assert order_issues.base_load_change({1: ("B", "08/01/2026", False)}) == ""
