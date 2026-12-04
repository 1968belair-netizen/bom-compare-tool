"""Other-model groups and variant groups without selection rule, no procurement 50 needed (jacob 2026-12-04).

Synthetic fixture tests/fixtures/reman_groups.py copies the structure of the real finding: a change
added 'Reman Housing <model>' groups (Assembly = X, no special procurement 50, no rule) to a family BOM.
"""

from openpyxl import load_workbook

import cs12_boms as c
import reman_groups as rg
import synthetic_boms as syn
from bom_compare import order_issues, parttypes
from bom_compare.cs12_loader import load_cs12_rows
from bom_compare.pipeline import RunOptions, run_full


def _run(tmp_path, with_od=False):
    sap = c.write(tmp_path / "SYN_CS12_2026-12-04.xlsx", rg.sap_rows(with_od=with_od))
    mac = tmp_path / "mac.csv"
    syn.macola_query_result(model=rg.MODEL, tree=rg.MACOLA_TREE).to_csv(mac, index=False)
    return run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "r.xlsx"))


def _row(run, part):
    l1 = run.side_by_side
    rows = l1[l1["Part"] == part]
    assert len(rows) == 1, part
    return rows.iloc[0]


def test_groups_found_without_procurement_50(tmp_path):
    res = _run(tmp_path)
    found = {p.number: p for p in res.run.other_model if p.change == rg.CHANGE}
    assert set(found) == {"300009966", "300009967", "300009968", "300009837", "300084250"}
    assert found["300009966"].kind == order_issues.KIND_GROUP
    assert found["300009968"].kind == order_issues.KIND_GROUP
    assert found["300009967"].kind == order_issues.KIND_VARIANT
    # the group, its R1 subgroup and 4 parts: line counts kept
    assert all(found[n].line_count == 6 for n in ("300009966", "300009967", "300009968"))
    # this model's ordinary housing phantom is compared, not flagged
    assert "80001000" not in {p.part for p in res.run.other_model}


def test_findings_one_high_per_group_with_change(tmp_path):
    an = _run(tmp_path).run.anomalies
    other = an[an["Type"] == order_issues.OTHER_MODEL_GROUP]
    assert len(other) == 2 and set(other["Severity"]) == {"High"}
    variant = an[an["Type"].str.startswith(order_issues.VARIANT_GROUP)]
    assert list(variant["Type"]) == ["Variant group without selection rule: Reman Housing 7QE-12",
                                     "Variant group without selection rule: Reman cylinder head 7QE-12",
                                     "Variant group without selection rule: Reman valve"]
    assert (variant["Severity"] == "High").all()
    ours = an[(an["Type"] == order_issues.OTHER_MODEL_GROUP) | an["Type"].str.startswith(order_issues.VARIANT_GROUP)]
    assert len(ours) == 5
    for detail in ours["Detail"]:
        assert f"change {rg.CHANGE} valid from {rg.CHANGE_TEXT}" in detail


def test_contents_out_of_discrepancies(tmp_path):
    run = _run(tmp_path).run
    disc_parts = set(run.discrepancies["Part"])
    # valve plates and reman screws only exist inside the groups: not 'Missing in Macola'
    assert rg.VALVE_PLATE not in set(run.side_by_side["Part"])
    assert rg.REMAN_SCREW not in set(run.side_by_side["Part"])
    # only the real difference and the label pair (suggested on Cross-reference) are left
    assert disc_parts == {"80003000", rg.LABEL_M, rg.LABEL_S}
    assert _row(run, "80003000")["Status"] == "Qty differs"
    assert _row(run, rg.SCREW)["Status"] == "Match"


def test_explained_quantity_differences(tmp_path):
    run = _run(tmp_path).run
    for part in (rg.PISTON, rg.ROD):
        r = _row(run, part)
        assert r["Status"] == "Qty differs (explained by 3 groups without rules)"
        assert r["Severity"] == "Review"
        assert float(r["Macola qty"]) == 4 and float(r["SAP qty"]) == 16 and float(r["Difference"]) == 12
        assert "300009967" in r["Note"]
    groups = {p.number: p for p in run.other_model}
    assert sorted(groups["300009966"].explained) == sorted([rg.PISTON, rg.ROD])
    # grouped under the finding, not listed one by one on the findings sheet
    qty_issues = run.sap_findings[run.sap_findings["Theme"] == "Quantity differences"]
    assert list(qty_issues["Issue key"]) == ["QTY:80003000"]
    assert run.sap_findings["Theme"].tolist().count("Variant group without selection rule") == 3
    themes = list(run.sap_findings["Theme"])
    assert themes.count("Other-model group on the SAP BOM") == 2



def test_summary_lines(tmp_path):
    res = _run(tmp_path)
    info = dict(res.run.run_info)
    assert info[f"Groups added by change {rg.CHANGE} on {rg.CHANGE_TEXT}"] == 5
    assert info["Quantity differences explained by groups without rules"] == 2
    wb = load_workbook(res.path, read_only=True)
    cells = [str(v) for row in wb["Summary"].iter_rows(values_only=True) for v in row if v is not None]
    assert f"Groups added by change {rg.CHANGE} on {rg.CHANGE_TEXT}: 5" in cells
    assert "Other-model group on the SAP BOM (no special procurement 50)" in cells
    assert "Variant group without selection rule (shown separately)" in cells
    assert "Quantity differences explained by groups without rules" in cells
    assert info["Line check raw tabs"].startswith("OK")


def test_variant_needs_master_bom_and_unknown_kind_word():
    bom = load_cs12_rows(*c.split(rg.sap_rows()))
    own = order_issues.own_models(rg.MODEL)
    macola = list(syn.macola_query_result(model=rg.MODEL, tree=rg.MACOLA_TREE)["desc_1"])
    kw = dict(items=bom.items, macola_descriptions=macola)
    kinds = {p.number: p.kind for p in order_issues.find_other_model_phantoms(bom.lines, own, master_bom=True, **kw)}
    assert kinds["300009967"] == order_issues.KIND_VARIANT
    # production order (not a master BOM): the order picked the variant already
    kinds = {p.number for p in order_issues.find_other_model_phantoms(bom.lines, own, master_bom=False, **kw)}
    assert "300009967" not in kinds
    # Macola has the word REMAN: same kind as this model's group, not a variant
    kinds = {p.number for p in order_issues.find_other_model_phantoms(
        bom.lines, own, master_bom=True, items=bom.items, macola_descriptions=macola + ["REMAN HSG"],
        vocab=parttypes.default())}
    assert "300009967" not in kinds


def test_variant_with_object_dependency_not_flagged():
    rows = rg.sap_rows(with_od=True)
    hdr = rows[c.HEADER_ROW - 1]
    od = hdr.index(c.OD_HEADER)
    for r in rows[c.HEADER_ROW:]:
        if r[3] == "300009967":
            r[od] = "SEL_REMAN"
    bom = load_cs12_rows(*c.split(rows))
    macola = list(syn.macola_query_result(model=rg.MODEL, tree=rg.MACOLA_TREE)["desc_1"])
    found = order_issues.find_other_model_phantoms(bom.lines, order_issues.own_models(rg.MODEL), items=bom.items,
                                                   macola_descriptions=macola, master_bom=True)
    assert "300009967" not in {p.number for p in found}


def test_leaf_part_naming_a_model_is_not_a_group():
    rows = c.rows(rg.MATERIAL, rg.MATERIAL_DESC, [c.item(1, "0010", "80009000", "Gasket 7QE-14")])
    bom = load_cs12_rows(*c.split(rows))
    assert order_issues.find_other_model_phantoms(bom.lines, order_issues.own_models(rg.MODEL)) == []


# ------------------------------------------------------------------ v0.9.6 accuracy fixes (jacob 2026-12-04)

def test_cs12_quantity_multiplied_down_the_path(tmp_path):
    res = _run(tmp_path)
    r = _row(res.run, rg.CONROD)  # 2 rod assemblies x 1 conrod = 2 per compressor
    assert r["Status"] == "Match" and float(r["SAP qty"]) == 2
    assert dict(res.run.run_info)["SAP quantity basis"].startswith("CS12: Component quantity is per parent")


def test_cs12_loader_extended_qty_is_product_of_path():
    rows = c.rows("900000999", "SYN", [
        c.item(1, "0010", "81000000", "Assy", qty=2),
        c.item(2, "0010", "81000100", "Sub", qty=3),
        c.item(3, "0010", "81000110", "Part", qty=4),
    ], base=2)
    bom = load_cs12_rows(*c.split(rows))
    ext = dict(zip(bom.lines["part"], bom.lines["qty_extended"]))
    assert ext == {"81000000": 1.0, "81000100": 3.0, "81000110": 12.0}


def test_model_ranges_and_model_pattern(tmp_path):
    run = _run(tmp_path).run
    flagged = {p.part for p in run.other_model}
    # range that includes 7QE-12, and a terminal type that is not a model: compared normally
    assert "80005000" not in flagged and "80006000" not in flagged
    assert _row(run, rg.COVER)["Status"] == "Match"
    assert _row(run, rg.TERMINAL_SCREW)["Status"] == "Match"
    # range outside 7QE-12: other model
    assert "80008000" in flagged
    # order can't be determined: Review finding, compared normally
    an = run.anomalies
    check = an[an["Type"] == order_issues.MODEL_RANGE_CHECK]
    assert list(check["Part"]) == ["80007000"] and set(check["Severity"]) == {"Review"}
    assert _row(run, rg.RANGE_VALVE)["Status"] == "Match"


def test_range_position():
    own = order_issues.own_models("4PE-12-2NU-0D")
    rng = order_issues.model_ranges("Housing cover 4VC-…to 4NC-12.2")[0]
    assert order_issues.range_position(rng, own) == order_issues.RANGE_INSIDE
    rng = order_issues.model_ranges("x 4VC..4NC-12")[0]
    assert order_issues.range_position(rng, own) == order_issues.RANGE_INSIDE
    rng = order_issues.model_ranges("x 4VE-7 TO 4TE-12")[0]
    assert order_issues.range_position(rng, own) == order_issues.RANGE_OUTSIDE
    rng = order_issues.model_ranges("x 2KC..4NC-12")[0]
    assert order_issues.range_position(rng, own) == order_issues.RANGE_UNKNOWN
    assert order_issues.model_keys("Terminal VGA-110A", digit=True) == []
    assert order_issues.model_keys("Reman Housing 4PE-12", digit=True)[0][0] == "4PE12"


def test_packaging_group_contents_are_packaging(tmp_path):
    run = _run(tmp_path).run
    assert set(run.packaging["Part"]) >= {rg.BOLT, rg.SHIP_LABEL}
    assert rg.BOLT not in set(run.side_by_side["Part"])


def test_label_suggestions():
    from bom_compare.macola_loader import load_macola_frame
    from bom_compare.matching import SUGGESTED, match_parts
    tree = [(1, "963-7000-03", "LABEL,A", "", 1, "EA", {}), (1, "80011000", "LABEL,WARNING HOT", "", 1, "EA", {}),
            (1, "80011001", "LABEL,OTHER", "", 1, "EA", {})]
    mac = load_macola_frame(syn.macola_query_result(model=rg.MODEL, tree=tree), model=rg.MODEL).lines
    sap = load_cs12_rows(*c.split(c.rows("900000999", "SYN", [
        c.item(1, "0010", "500070631", "Label B"), c.item(1, "0020", "500070999", "label,warning  HOT"),
        c.item(1, "0030", "700070999", "LABEL,OTHER")]))).lines
    t = match_parts(mac, sap)
    sug = t[t["Status"] == SUGGESTED]
    pairs = set(zip(sug["Macola part"], sug["SAP part"]))
    assert pairs == {("963700003", "500070631"), ("80011000", "500070999")}
    assert set(sug["Confidence"]) == {"High"}
