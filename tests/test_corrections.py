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


# ---- combined rows (jacob's review of the first Corrections file, 2026-12-04), FAKE data

_GRP = {"pur_or_mfg": "M", "stocked_fg": "N"}
COMBINE_MACOLA = [
    (1, "80100000", "GRP,SGHT GLS,C4", "", 1, "EA", _GRP),
    (2, "80100100", "SGHT GLS,COMP,C4", "", 2, "EA", {}),
    (2, "80100200", "O-RING,SGHT GLS,C4", "", 2, "EA", {}),
    (2, "80100300", "SCR,HHC,M6X18", "", 6, "EA", {}),
    (1, "80300011", "GSKT,FLAT REPLACES 803000-01", "", 7, "EA", {}),
    (1, "80400000", "GRP,PNT,C4", "", 1, "EA", _GRP),
    (2, "80400155", "REPLACED BY 804011-50-2K PNT,GRN,BITZER,DTM,55 GA DRUM", "", 0.085, "GA", {}),
    (1, "80500002", "OBSOLETE LBL,BITZER,NEW", "", 1, "EA", {}),
    (1, "80990000", "GRP,NO SELECTION, EMPTY PHANTOM FOR BOM USAGE", "", 1, "EA", _GRP),
    (1, "80600000", "MOTOR", "", 1, "EA", {}),
]


def _combine_sap():
    items = [
        c.item(1, "0010", "80100000", "Sight glass set", phantom=True),
        c.item(2, "0010", "80100100", "Sight glass", qty=1),
        c.item(2, "0020", "80100200", "O-ring", qty=1),
        c.item(2, "0030", "80100300", "Hexagon screw", qty=3),
        c.item(1, "0020", "80300011", "Flat gasket", qty=3),
        c.item(1, "0030", "80200000", "Gasket set valve pipe", qty=1),
        c.item(2, "0010", "80300001", "Gasket flange", qty=4),
        c.item(1, "0040", "80400044", "ALEXIT-top coat green", qty=0.295, uom="KG", phantom=True),
        c.item(2, "0010", "500006996", "PNT,GRN,BITZER,DTM,50 GA DRUM", qty=0.04, uom="GAL"),
        c.item(1, "0050", "80400046", "ALEXIT-hardener 455", qty=0.037, uom="KG", phantom=True),
        c.item(1, "0060", "80400047", "SEEVENAX-primer 113-66", qty=0.394, uom="KG", phantom=True),
        c.item(1, "0070", "80400048", "SEEVENAX-hardener 115-33", qty=0.031, uom="KG", phantom=True),
        c.item(1, "0080", "80600000", "Motor"),
    ]
    return c.rows(rg.MATERIAL, rg.MATERIAL_DESC, items)


def _combined(tmp_path):
    sap, mac = _files(tmp_path, rows=_combine_sap(), tree=COMBINE_MACOLA)
    res = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o",
                              output="corrections"))
    return res.corrections


def test_replacement_pair_is_one_row(tmp_path):
    corr = _combined(tmp_path)
    row = {x.key: x for x in corr.rows}["REPL:80300011:80300001"]
    assert row.severity == "Review" and row.clears == 2
    assert "Part-number change, quantity matches (Macola 7 = SAP 3 × 80300011 + 4 × 80300001 in kit 80200000)" \
        in row.what
    assert "Replace 80300001 with 80300011 in 80200000, or accept the old number." in row.what
    assert {e["Part number"] for e in row.lines} == {"80300011", "80300001"}


def test_quantity_differences_in_one_group_are_one_row(tmp_path):
    corr = _combined(tmp_path)
    rows = [x for x in corr.rows if x.cause == corrections.GROUP_QTY]
    assert len(rows) == 1 and rows[0].clears == 3
    what = rows[0].what
    assert "SAP group 80100000" in what and "Macola group 80100000" in what
    assert "SAP group has half of Macola's quantities" in what and "missing in SAP, or one extra in Macola" in what
    assert not any(x.key.startswith("QTY:801") for x in corr.rows)  # no separate quantity rows


def test_paint_is_one_row_in_gallons(tmp_path):
    corr = _combined(tmp_path)
    paint = [x for x in corr.rows if x.cause == corrections.PAINT]
    assert len(paint) == 1
    p = paint[0]
    assert "Macola 0.085 gal" in p.what and "SAP 0.0118 gal" in p.what and "500006996" in p.what
    assert "SAP 2-part system; Macola 1-part DTM paint" in p.what
    for num in ("80400046", "80400047", "80400048"):
        assert num in p.what
    assert not any("not on the BOM" in x.what for x in corr.rows)
    listed = " ".join(e["Part number"] for e in p.lines)
    for num in ("80400155", "500006996", "80400046", "80400047", "80400048"):
        assert num in listed  # every paint line on the Evidence sheet


def test_macola_leftovers_need_no_action(tmp_path):
    corr = _combined(tmp_path)
    assert {x.key for x in corr.no_action} == {"LEFTOVER:80500002", "LEFTOVER:80990000"}
    assert all(x.severity == corrections.INFO for x in corr.no_action)
    assert "2 need no action (Macola leftovers)" in corr.sentence
    assert not corr.remaining  # everything else is explained
    wb = load_workbook(sorted((tmp_path / "o").glob("*_CORRECTIONS_*.xlsx"))[0])
    cells = [r[0] for r in wb["Corrections"].iter_rows(values_only=True)]
    assert corrections.NO_ACTION_TITLE in cells


def test_quantity_wording_drops_equivalent_units():
    assert corrections._from_to(3, "PC", 4, "EA") == "from 3 to 4"
    assert corrections._from_to(3, "KG", 4, "EA") == "from 3 KG to 4 EA"
