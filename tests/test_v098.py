"""v0.9.8 (jacob 2026-12-07): model list, production-order list layout, Corrections items g-q, family view, Diego check.

Synthetic data only (invented part numbers and models)."""

import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

import cs12_boms as c
import reman_groups as rg
import synthetic_boms as syn
from bom_compare import corrections, diego_check, family, model_list
from bom_compare.pipeline import RunOptions, run_full
from bom_compare.sap_loader import load_sap_rawdata, parse_file_name


# ---------------------------------------------------------------- b. production-order list without Order path

def _order_list():
    cols = ["BOM Item", "Material", "Material Description", "Requirement Quantity", "Base Unit of Measure",
            "Item Category", "Phantom item"]
    rows = [
        ["0490", "80000001", "Seal", "1", "PC", "L", ""],  # direct order component
        ["0010", "80000100", "housing X", "1", "PC", "L", "X"],
        ["0010", "80000101", "Housing body", "1", "PC", "L", ""],
        ["0020", "80000102", "Shaft", "2", "PC", "L", ""],
        ["0411", "80000200", "Shut off valve (empty)", "1", "PC", "L", "X"],
        ["0412", "80000300", "Shut off valve compl.", "1", "PC", "L", "X"],
        ["0010", "80000301", "Valve", "1", "PC", "L", ""],
    ]
    return pd.DataFrame(rows, columns=cols)


def test_order_list_without_order_path_reads_phantoms_in_sequence():
    bom = load_sap_rawdata(_order_list(), source_name="BOM_6010_100099999_20261204.xlsx")
    lines = bom.lines.set_index("line_id")
    assert bom.header["layout"].startswith("rows in sequence")
    assert pd.isna(lines.loc[1, "parent_line_id"]) or lines.loc[1, "parent_line_id"] is None  # direct
    assert int(lines.loc[3, "parent_line_id"]) == 2 and int(lines.loc[4, "parent_line_id"]) == 2
    assert not bool(lines.loc[5, "has_children"])  # phantom followed by a phantom: empty
    assert int(lines.loc[7, "parent_line_id"]) == 6
    assert not bom.anomalies


def test_order_list_file_name():
    info = parse_file_name("BOM_6010_100034797_20261204.xlsx")
    assert info["material"] == "100034797" and info["plant"] == "6010" and info["date"] == "20261204"


def test_order_path_needs_both_columns():
    frame = _order_list().assign(**{"Order level": "1"})
    with pytest.raises(ValueError, match="Order path"):
        load_sap_rawdata(frame)


# ---------------------------------------------------------------- a. model list

def _model_list(path, model=rg.MODEL, material=rg.MATERIAL, family_name="QE7"):
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["ord_no", "item_no", "ZMAV 6010", "rtg_no"])
    ws.append(["1", model, f"000000000{material}", family_name])
    ws.append(["2", "9XX-1-2NU-0D", "#N/A", "QE9"])
    t = wb.create_sheet("Tabelle1")
    t.append(["Old material no.", "Material", "MTyp", "Old material no.", "BUn", "Material Description"])
    t.append([model, f"000000000{material}", "ZMAV", model, "ST", "invented model"])
    wb.save(path)
    return path


def test_model_list_reads_material_type_and_family(tmp_path):
    ml = model_list.read(_model_list(tmp_path / "list.xlsx"))
    e = ml.find(rg.MODEL)
    assert (e.material, e.material_type, e.family, e.type_text) == (rg.MATERIAL, "ZMAV", "QE7", "ZMAV variant")
    assert ml.find_material(rg.MATERIAL) is e
    assert ml.find("9XX-1-2NU-0D").material == ""  # #N/A = no SAP material yet


def _files(tmp_path, items=None, tree=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    sap = c.write(tmp_path / "SYN_CS12_2026-12-04.xlsx", c.rows(rg.MATERIAL, rg.MATERIAL_DESC, items or rg.items()))
    mac = tmp_path / "mac.csv"
    syn.macola_query_result(model=rg.MODEL, tree=tree or rg.MACOLA_TREE).to_csv(mac, index=False)
    return sap, mac


def test_model_list_fills_variant_and_family(tmp_path):
    sap, mac = _files(tmp_path)
    ml = _model_list(tmp_path / "list.xlsx")
    res = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o", model_list=ml,
                              output="both"))
    info = dict(res.run.run_info)
    assert info["SAP material type"] == "ZMAV variant" and info["Family (rtg_no)"] == "QE7"
    assert info["Configured material (variant)"] == rg.MATERIAL  # filled in from the list
    top = dict(res.corrections.info)
    assert top["Family (rtg_no)"] == "QE7"
    assert res.corrections.corrections[0].what.startswith("Fix on master BOM of family QE7 (seen on ZMAV variant")


# ---------------------------------------------------------------- g, h: units and manufacturing steps

def test_liquids_are_the_same_amount_in_l_and_gal():
    assert corrections._same_amount(0.69, "GA", 2.6, "L")
    assert corrections._same_amount(2.6, "L", 0.69, "GAL")
    assert not corrections._same_amount(1, "KG", 1, "L")  # KG is never converted
    assert not corrections._same_amount(1, "GA", 2.6, "L")


@pytest.mark.parametrize("number, desc, kind", [
    ("301115-01-X", "SHFT,ECC,C4,5-10HP,MACH LBR", "machining labour"),
    ("302371-25-X", "HEAD,CYL,MACH LB NEW ECOLINE", "machining labour"),
    ("501115-00", "SHFT,ECC,RAW,5.5..20HP,PUMP", "raw casting"),
    ("502371-50", "HEAD,CYL,CE4,AIR,RAW CSTG NEW ECOLINE", "raw casting"),
    ("505235-00", "SOMETHING", "raw casting"),
    ("302371-25", "HEAD,CYL,CE4,AIR,MFLR", ""),
    ("099002102X", "GRP,PCKG,BAGS", ""),
])
def test_manufacturing_steps(number, desc, kind):
    assert corrections.manufacturing_step(number, desc) == kind


# ---------------------------------------------------------------- m, p: SAP-only group, CO2 part

def test_sap_only_group_is_one_row_and_co2_part_is_high(tmp_path):
    items = rg.items() + [
        c.item(1, "0300", "80004929", "Fan stud parts", phantom=True),
        c.item(2, "0010", "80004930", "Stud M8", qty=4),
        c.item(2, "0020", "80004931", "Nut M8", qty=4),
        c.item(1, "0310", "80083681", "Bag parts", phantom=True),
        c.item(2, "0010", "80006994", "INSTR QR,KB-120-8,SEMIHERM,CO2"),
    ]
    sap, mac = _files(tmp_path, items=items)
    corr = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o",
                               output="corrections")).corrections
    by_key = {x.key: x for x in corr.corrections}
    grp = by_key["SAP-GROUP:80004929"]
    assert grp.clears == 2 and grp.severity == "High"
    assert "group without selection rule or not used in US; add a rule or remove it" in grp.what
    co2 = by_key["CO2:80006994"]
    assert co2.severity == "High" and "CO2 instruction on a non-CO2 compressor" in co2.what


# ---------------------------------------------------------------- k, q: family view

def _corr(keys):
    out = [corrections.Correction(corrections.REMAINING, k, f"Fix on master BOM of family CE4 (seen on X): do {k}",
                                  "", "High") for k in keys]
    return corrections.Corrections(corrections=out, remaining=[], no_action=[], gone=[], total=0, matched=0,
                                   converted=0, info=[], sentence="")


def test_family_and_global_findings():
    others = [family.OtherRun("M-2", "CE4", None, "2026-12-07", {"QTY:1": "", "DUP:9": ""}),
              family.OtherRun("M-3", "BE6", None, "2026-12-07", {"DUP:9": ""})]
    rows = family.build(_corr(["QTY:1", "DUP:9", "ONLY:5"]), "M-1", "CE4", others)
    assert [(r.scope, r.key, r.models) for r in rows] == [
        ("Global", "DUP:9", ["M-1", "M-2", "M-3"]),
        ("Family CE4", "QTY:1", ["M-1", "M-2"]),
    ]
    assert rows[0].text == "Probable global fix: do DUP:9"
    assert rows[1].text == "Probable fix on the CE4 master BOM: do QTY:1"


def test_family_sheet_from_other_workbooks(tmp_path):
    sap, mac = _files(tmp_path / "in")
    ml = _model_list(tmp_path / "list.xlsx")
    first = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "out" / "a",
                                output="corrections", model_list=ml)).corrections_path
    # the same findings saved as another model of the family
    wb = load_workbook(first)
    for row in wb["Corrections"].iter_rows():
        if row[0].value == "Model":
            row[1].value = "7QE-99-2NU-0D"
    wb.save(first)
    res = run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "out" / "b",
                              output="corrections", model_list=ml, family_folder=tmp_path / "out"))
    wb = load_workbook(res.corrections_path)
    assert "Family findings" in wb.sheetnames
    cells = [r for r in wb["Family findings"].iter_rows(values_only=True)]
    assert any(r[0] == "Family QE7" and str(r[1]).startswith("Probable fix on the QE7 master BOM") for r in cells)


# ---------------------------------------------------------------- Diego check

def _diego(path):
    wb = Workbook()
    ws = wb.active
    orange, red = PatternFill("solid", fgColor="FFC000"), PatternFill("solid", fgColor="FF0000")
    ws.append(["SAP", None, None, None, "MACOLA", None, None])
    ws.append(["80003000", "Group", None, "1", "80003000", "GRP", None])
    ws.append(["80003100", "Screw", None, " 2", "80003100", "SCR", None])  # matched pair
    ws.append([None] * 7)
    ws.append(["80009416", "SE-B5 group", None, None, "NA", None, None])
    ws["A5"].fill = orange
    ws.append([None] * 7)
    ws.append([None, None, None, "1", "99000600", "GRP,PKG", None])
    ws["E7"].fill = red
    ws.append([None, None, None, " 2", "39401701", "BOX", None])
    wb.save(path)
    return path


def _tool(path, evidence):
    wb = Workbook()
    ws = wb.active
    ws.title = "Corrections"
    ws.append(["CORRECTIONS"])
    ws.append([""])
    ws.append(["SAP export date", "2026-12-04"])
    ws.append(["Model", "7QE-12"])
    ws.append(["#", corrections.WHAT, "Why", "Clears", "Severity", "Confidence", "Status", "Checked by", "Notes",
               "Key"])
    ws.append([1, "Duplicate in SAP: 80703503 under 80009416 and 80000671", "", 2, "High", "Exact", "Open", "", "",
               "DUP:80703503"])
    ws.append([2, "Review packaging separately", "", 1, "Review", "Judgment", "Open", "", "", "PACKAGING"])
    ws.append([3, "check 80003100", "", 1, "High", "Exact", "Open", "", "", "ONLY-SAP:80003100"])
    ev = wb.create_sheet("Evidence")
    ev.append(["EVIDENCE"])
    ev.append([""])
    ev.append(["Correction #", "Part number", "Description", "Macola qty", "Macola unit", "SAP qty", "SAP unit",
               "SAP path", "Change number", "Difference"])
    for r in evidence:
        ev.append(r)
    wb.save(path)
    return path


def test_diego_check_measures_findings(tmp_path):
    tool = diego_check.read_tool(_tool(tmp_path / "corr.xlsx", [
        [1, "80703503", "SE-B5", 1, "PC", 2, "PC", "", "", "Qty differs"],
        [2, "394017-01", "BOX", 1, "EA", "", "", "", "", "Missing in SAP"],
        [3, "80003100", "Screw", "", "", 1, "PC", "", "", "Missing in Macola"],
    ]))
    d = diego_check.read_diego(_diego(tmp_path / "diego.xlsx"))
    m = diego_check.measure(tool, d)
    results = {f.row: f.result for f in m.flags}
    assert results == {5: "caught", 7: "caught"}  # orange SE-B5 group named in the duplicate row; packaging block
    assert [(c[1], c[2]) for c in m.contradictions] == [("80003100", 3)]  # Diego shows it as a matched pair
    assert [x[0] for x in m.to_confirm] == []
    text = diego_check.measure_markdown(m, tool, d, "7QE-12")
    assert "Diego's flags caught: 2 of 2" in text and "Contradictions: 1." in text


# ---------------------------------------------------------------- i, n, o: nested parts, replacements, 099 packaging

NESTED, OLD, NEW, PKG_GRP, PKG_PART = "80020100", "80020200", "80020201", "099-1234-00", "80020300"


def _accuracy_run(tmp_path):
    tree = rg.MACOLA_TREE + [
        (1, "80020000", "ASSY,VALVE", "", 1, "EA", {"pur_or_mfg": "M"}),  # i: part nested 3 deep in Macola
        (2, "80020010", "ASSY,VALVE BODY", "", 1, "EA", {"pur_or_mfg": "M"}),
        (3, NESTED, "SPRING,VALVE", "", 2, "EA", {}),
        (1, OLD, "USE UP STCK, RPLCD BY 80020201", "", 1, "EA", {}),  # n: SAP already has the new number
        (1, PKG_GRP, "GRP,PKG,CRATE", "", 1, "EA", _N_GRP_TEST),  # o: Macola 099 packaging group
        (2, PKG_PART, "CRATE,WOOD", "", 1, "EA", {}),
    ]
    items = rg.items() + [
        c.item(1, "0400", NESTED, "Valve spring", qty=2),
        c.item(1, "0410", NEW, "Valve new"),
    ]
    sap, mac = _files(tmp_path, items=items, tree=tree)
    return run_full(RunOptions(sap_file=sap, macola_file=mac, model=rg.MODEL, out=tmp_path / "o",
                               output="corrections")).corrections


_N_GRP_TEST = {"pur_or_mfg": "M", "stocked_fg": "N"}


def test_nested_replacement_and_packaging(tmp_path):
    corr = _accuracy_run(tmp_path)
    rows = corr.corrections + corr.remaining + corr.no_action
    assert not any(NESTED in r.key for r in rows)  # 3 deep in Macola, flat in SAP: matched, not missing
    assert not any(OLD in r.key for r in rows if r.severity == "High")
    assert not any(NEW in r.key and r.severity == "High" for r in rows)  # 80020200 -> 80020201 is a match
    pack = [r for r in rows if r.key == "PACKAGING"]
    assert pack and any(PKG_PART in " ".join(str(e.get("Part number", "")) for e in r.lines) for r in pack)
