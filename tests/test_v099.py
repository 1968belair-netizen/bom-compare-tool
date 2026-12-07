"""v0.9.9 (jacob 2026-12-07): CS12 'Assignment number', master no-rule rows, master trace. Fake data only."""

import cs12_boms as c
import reman_groups as rg
import synthetic_boms as syn
from bom_compare import corrections, master
from bom_compare.cs12_loader import load_cs12_file
from bom_compare.pipeline import RunOptions, run_full

KMAT = "900000100"
OLD, NEW = "500000000001", "500000000099"


def _write(path, material, items, with_assignment=True):
    sheet = c.rows(material, "SYN MASTER", items, with_od=with_assignment)
    if with_assignment:
        sheet[7][-1] = "Assignment number"  # header row (row 8): the new last CS12 column
    return c.write(path, sheet)


def _master_items():
    return [
        c.item(1, "0010", "80001000", "Housing parts 7QE-12", phantom=True, od="786132"),
        c.item(2, "0010", rg.PISTON, "Piston", 4, od="0"),
        c.item(1, "0130", "80800671", "Parts for housing", phantom=True, od="786149"),
        c.item(2, "0150", "80610121", "Plug", 3, chg=NEW, od="0"),
        c.item(2, "0160", "80703503", "Control module", chg=NEW, od="0"),  # added later, no rule
        c.item(1, "1330", "80809416", "Control module group", phantom=True, od="786279"),
        c.item(2, "0010", "80703503", "Control module", od="0"),  # the group's own content
        c.item(1, "1940", "80419118", "Acc. kit op. instruction", od="0"),
        c.item(1, "2390", "80004966", "Reman Housing 7QE-14", phantom=True, chg=NEW, od="0"),
        c.item(2, "0010", "80004100", "Rod", chg=NEW, od="0"),
        c.item(1, "2400", "80004967", "Reman Housing 7QE-20", phantom=True, chg=NEW, od=""),
        c.item(2, "0010", "80004100", "Rod", chg=NEW, od="0"),
    ]


def test_assignment_number_is_read_and_older_exports_still_load(tmp_path):
    bom = load_cs12_file(_write(tmp_path / "m.xlsx", KMAT, _master_items()))
    assert bom.has_od_column
    top = bom.items[bom.items["level"] == 1].set_index("item")
    assert bool(top.loc["0010", "has_od"]) and not bool(top.loc["2390", "has_od"]) and not bool(top.loc["2400", "has_od"])
    old = load_cs12_file(_write(tmp_path / "old.xlsx", KMAT, _master_items(), with_assignment=False))
    assert not old.has_od_column and len(old.lines) == len(bom.lines)


def test_master_lines_added_without_rule(tmp_path):
    m = master.load(_write(tmp_path / "m.xlsx", KMAT, _master_items()))
    assert [x.item for x in master.no_rule_top(m)] == ["1940", "2390", "2400"]
    assert [x.applies_to_all for x in master.no_rule_top(m)] == [True, False, False]
    assert master.trace_text(m, "80703503", "80800671", ["80809416", "80800671"]) == (
        "80703503 added to 80800671 item 0160 by 500000000099, no rule; 80809416 already supplies it "
        "→ remove item 0160.")
    assert master.trace_text(m, "80703503", "80809416") == ""  # same change as its group: the group's content
    assert master.trace_text(m, rg.PISTON, "80001000") == ""


def test_master_export_lists_rule_less_items_by_change(tmp_path):
    own = rg.items()[:4]
    for it in own:
        it["od"] = "786132"  # this model's items have rules
    sap = _write(tmp_path / "SYN_KMAT_CS12_2026-12-07.xlsx", KMAT, own + _master_items()[7:])
    mac = tmp_path / "mac.csv"
    syn.macola_query_result(model=rg.MODEL, tree=rg.MACOLA_TREE).to_csv(mac, index=False)
    corr = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o",
                               output="corrections")).corrections
    by_key = {x.key: x for x in corr.corrections}
    row = by_key[f"NO-RULE:CHANGE:{NEW}"]
    assert row.severity == "High" and "items 2390, 2400" in row.what and "2 level-1 items without selection rule" in row.what
    assert row.clears >= 2  # the reman groups' lines are explained by it
    kit = by_key["NO-RULE-ALL:80419118"]
    assert kit.severity == corrections.INFO and "applies to every variant" in kit.what


def test_variant_duplicate_says_which_master_item_to_remove(tmp_path):
    m = master.load(_write(tmp_path / "m.xlsx", KMAT, _master_items()))
    variant = [
        c.item(1, "0130", "80800671", "Parts for housing", phantom=True),
        c.item(2, "0160", "80703503", "Control module", chg=NEW),
        c.item(1, "1330", "80809416", "Control module group", phantom=True),
        c.item(2, "0010", "80703503", "Control module"),
    ]
    sap = c.write(tmp_path / "SYN_CS12_2026-12-07.xlsx", c.rows(rg.MATERIAL, rg.MATERIAL_DESC, variant))
    mac = tmp_path / "mac.csv"
    syn.macola_query_result(model=rg.MODEL, tree=[
        (1, "80809416", "GRP,CONTROL", "", 1, "EA", {"pur_or_mfg": "M", "stocked_fg": "N"}),
        (2, "80703503", "MODULE,CONTROL", "", 1, "EA", {}),
    ]).to_csv(mac, index=False)
    corr = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o",
                               output="corrections", master_file=m.path)).corrections
    dup = {x.key: x for x in corr.corrections}["DUP:80703503"]
    assert dup.severity == "High"
    assert ("Master 900000100: 80703503 added to 80800671 item 0160 by 500000000099, no rule; 80809416 already "
            "supplies it → remove item 0160.") in dup.what
