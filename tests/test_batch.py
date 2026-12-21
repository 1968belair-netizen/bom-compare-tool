"""Bulk folder mode: names, fallback mapping, Not matched, one bad file never stops the batch."""

import pandas as pd
from openpyxl import load_workbook

import synthetic_boms as syn
from bom_compare import batch
from bom_compare.__main__ import main
from bom_compare.macola_loader import load_macola_frame
from bom_compare.ui import controller

ZMAV = syn.SAP_MATERIAL.lstrip("0")  # 900000100
OTHER_MODEL = "TST-200-SYN"


def _loader(known=(syn.MACOLA_MODEL, OTHER_MODEL)):
    calls = []

    def load(model, as_of):
        calls.append(model)
        if model.upper() in known:
            frame = syn.macola_query_result(model=model.upper())
        else:
            frame = syn.macola_query_result().iloc[0:0]
        return load_macola_frame(frame, model=model, as_of=as_of), [("Macola settings", "fake")]

    load.calls = calls
    return load


def _model_list(path, rows):
    with pd.ExcelWriter(path) as w:
        pd.DataFrame(rows, columns=["Old material no.", "Material", "MTyp"]).to_excel(w, sheet_name="Tabelle1", index=False)
        pd.DataFrame([["TST-900-SYN", "Use -0DH model", "000000000900000900", "TST-900-0DH", ""]],
                     columns=["Column1", "Column12", "Column2", "Column3", "Column4"]).to_excel(
            w, sheet_name="Sheet1", index=False)
    return path


def _make_folder(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx")  # good: name model exists
    syn.write_sap_file(f / f"{ZMAV[:-1]}9_{syn.MACOLA_MODEL}.xlsx")  # typed ZMAV wrong: export wins, flagged
    syn.write_sap_file(f / f"{ZMAV}_TYPO-MODEL.xlsx")  # model typo: found through the model list
    syn.write_sap_file(f / "nonsense.xlsx")  # no model in the name: ZMAV from the export, found by the list
    pd.DataFrame({"a": [1]}).to_excel(f / "notes.xlsx", sheet_name="Sheet1", index=False)  # not an export
    (f / "readme.txt").write_text("ignored")
    (f / "broken.xlsx").write_bytes(b"not an excel file")
    return f


def test_parse_name():
    assert batch.parse_name("100034639_2CES-3-2DU-0D.xlsx") == ("100034639", "2CES-3-2DU-0D")
    assert batch.parse_name("10003517_6he-35-2nu-1d (1).xlsx") == ("10003517", "6HE-35-2NU-1D")
    assert batch.parse_name("nonsense.xlsx") == ("", "")
    assert batch.parse_name("BOM_6010_100034797_20261204.xlsx") == ("", "")


def test_batch_end_to_end(tmp_path):
    folder = _make_folder(tmp_path)
    ml = _model_list(tmp_path / "list.xlsx", [[syn.MACOLA_MODEL, f"{'0' * 9}{ZMAV}", "ZMAV"]])
    loader = _loader()
    res = batch.run_batch(batch.BatchOptions(folder=folder, out=tmp_path / "out", model_list=ml,
                                             macola_loader=loader, as_of="2026-12-03"))
    by = {r.file: r for r in res.rows}
    assert len({r.output for r in res.rows if r.output}) == res.count(batch.DONE)  # no overwriting
    assert len(res.rows) == 6  # readme.txt is not an Excel file and is ignored
    good = by[f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx"]
    assert good.status == batch.DONE and good.how == batch.BY_NAME and good.model == syn.MACOLA_MODEL
    assert good.output.is_file() and sum(good.counts.values()) > 0
    wrong = by[f"{ZMAV[:-1]}9_{syn.MACOLA_MODEL}.xlsx"]
    assert wrong.status == batch.DONE and wrong.zmav == ZMAV and "export is used" in " ".join(wrong.notes)
    typo = by[f"{ZMAV}_TYPO-MODEL.xlsx"]
    assert typo.status == batch.DONE and typo.how == batch.BY_MAPPING and typo.model == syn.MACOLA_MODEL
    assert "TYPO-MODEL" in " ".join(typo.notes)
    assert by["nonsense.xlsx"].status == batch.DONE and by["nonsense.xlsx"].how == batch.BY_MAPPING
    assert by["notes.xlsx"].status == batch.SKIPPED and "RawData" in by["notes.xlsx"].notes[0]
    assert by["broken.xlsx"].status == batch.SKIPPED
    assert loader.calls.count(syn.MACOLA_MODEL) == 1  # looked up once, not per file

    wb = load_workbook(res.summary_path)
    ws = wb["Batch summary"]
    header = [c.value for c in ws[4]]
    assert header[:5] == ["File", "Status", "ZMAV", "Macola model", "How matched"]
    assert ws.max_row == 4 + 6
    linked = [c for c in ws["J"][4:] if c.hyperlink]
    assert len(linked) == res.count(batch.DONE)


def test_not_matched_when_no_model_anywhere(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_NO-SUCH-MODEL.xlsx")
    syn.write_sap_file(f / "other.xlsx")
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "out", macola_loader=_loader()))
    assert [r.status for r in res.rows] == [batch.NOT_MATCHED, batch.NOT_MATCHED]
    assert "Macola has no BOM lines" in res.rows[0].notes[0]
    assert res.summary_path.is_file()


def test_one_file_failing_does_not_stop_the_batch(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx")
    syn.write_sap_file(f / f"{ZMAV}_{OTHER_MODEL}.xlsx")
    good = _loader()

    def flaky(model, as_of):
        if model == OTHER_MODEL:
            raise RuntimeError("connection dropped")
        return good(model, as_of)

    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "out", macola_loader=flaky))
    by = {r.model or r.file: r for r in res.rows}
    assert res.count(batch.DONE) == 1 and res.count(batch.NOT_MATCHED) == 1
    assert "connection dropped" in by[f"{ZMAV}_{OTHER_MODEL}.xlsx"].notes[0]


def test_schedule_replacement_is_only_a_note(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx")
    ml = tmp_path / "list.xlsx"
    with pd.ExcelWriter(ml) as w:
        pd.DataFrame([[syn.MACOLA_MODEL, ZMAV, "ZMAV"]], columns=["Old material no.", "Material", "MTyp"]).to_excel(
            w, sheet_name="Tabelle1", index=False)
        pd.DataFrame([[syn.MACOLA_MODEL, "Use -0DH model", "1", "TST-100-0DH", ""]],
                     columns=["Column1", "Column12", "Column2", "Column3", "Column4"]).to_excel(
            w, sheet_name="Sheet1", index=False)
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "o", model_list=ml, macola_loader=_loader()))
    r = res.rows[0]
    assert r.model == syn.MACOLA_MODEL and "Use -0DH model" in " ".join(r.notes) and "not used automatically" in r.notes[0]


def test_cli_folder_option_and_form_detection(tmp_path, monkeypatch, capsys):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx")
    monkeypatch.setattr(batch, "_live_loader", lambda: (_loader(), None))
    assert main(["--sap-folder", str(f), "--out", str(tmp_path / "o")]) == 0
    assert "Batch_summary_" in capsys.readouterr().out
    v = controller.FormValues(sap_file=str(f))
    assert controller.is_batch(v) and not controller.is_batch(controller.FormValues(sap_file=str(f / "x.xlsx")))
    assert controller.build_batch_options(v).folder == f


# ---------------------------------------------------------------- pasted list ("Limit to list")

def test_entry_key_shapes():
    k = batch.entry_key
    assert k(" 4pe-12-2nu-1d ") == k("4PE 12 2NU 1D") == "4PE122NU1D"
    assert k("2DME-5-4SU-0K") != k("2DME-5-4SU-00")  # a K suffix is never stripped
    assert k("2N.2Q") == "2N.2Q" and k("S4G-12.2Y-2NU") == "S4G12.2Y2NU"  # dots stay
    assert k("000000000100034662") == k("100034662") == "100034662"
    assert k("4NFCY") == "4NFCY" and k("MCI-024-01") == "MCI02401"
    assert k("2DME-5-4SU-00") == "2DME54SU00"  # trailing zeros of a model stay


def test_parse_only_ignores_blanks_and_duplicates():
    text = "2N.2Q\n\n  \n2n.2q\n4NFCY\t extra\r\n100034662\n000000000100034662\n"
    assert batch.parse_only(text) == ["2N.2Q", "4NFCY", "100034662"]
    assert batch.parse_only(None) == [] and batch.parse_only("") == []


def _only_folder(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx")       # on the list by model
    syn.write_sap_file(f / f"100000001_{OTHER_MODEL}.xlsx")          # on the list by ZMAV (leading zeros)
    syn.write_sap_file(f / "100000002_2DME-5-4SU-00.xlsx")           # not on the list
    syn.write_sap_file(f / "100000003_2DME-5-4SU-0K.xlsx")           # not on the list (K is a different model)
    return f


def test_only_limits_the_run_and_reports_gaps(tmp_path):
    f = _only_folder(tmp_path)
    only = ["tst 100 syn", "000000000100000001", "2DME-5-4SU-0K", "S4G-12.2Y-2NU", "4NFCY"]
    only.remove("2DME-5-4SU-0K")
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "o", macola_loader=_loader(), only=only))
    files = [r.file for r in res.rows if r.status != batch.NO_FILE]
    assert sorted(files) == sorted([f"{ZMAV}_{syn.MACOLA_MODEL}.xlsx", f"100000001_{OTHER_MODEL}.xlsx"])
    assert res.count(batch.DONE) == 2
    gaps = [r for r in res.rows if r.status == batch.NO_FILE]
    assert sorted(g.model or g.zmav for g in gaps) == ["4NFCY", "S4G-12.2Y-2NU"]
    ws = load_workbook(res.summary_path)["Batch summary"]
    assert ws["B5"].value == batch.NO_FILE and ws["B6"].value == batch.NO_FILE  # at the top
    assert ws.max_row == 4 + 4  # files not on the list are not listed
    assert "Limited to 4" in ws["A2"].value


def test_only_matches_by_fallback_mapping_model(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / f"{ZMAV}_TYPO-MODEL.xlsx")
    ml = _model_list(tmp_path / "list.xlsx", [[syn.MACOLA_MODEL, f"{'0' * 9}{ZMAV}", "ZMAV"]])
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "o", model_list=ml,
                                             macola_loader=_loader(), only=[syn.MACOLA_MODEL]))
    assert res.count(batch.DONE) == 1 and res.count(batch.NO_FILE) == 0


def test_only_matches_unparseable_name_through_export_header(tmp_path):
    f = tmp_path / "exports"
    f.mkdir()
    syn.write_sap_file(f / "nonsense.xlsx")
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "o", macola_loader=_loader(), only=[ZMAV]))
    assert [r.file for r in res.rows] == ["nonsense.xlsx"]


def test_empty_list_runs_whole_folder_and_nothing_matching_still_writes_summary(tmp_path):
    f = _only_folder(tmp_path)
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "o", macola_loader=_loader(), only=[]))
    assert len(res.rows) == 4
    res = batch.run_batch(batch.BatchOptions(folder=f, out=tmp_path / "o2", only=["4NFCY"]))  # no Macola needed
    assert [r.status for r in res.rows] == [batch.NO_FILE] and res.summary_path.is_file()


def test_cli_only_file_and_remembered_list(tmp_path, monkeypatch, capsys):
    f = _only_folder(tmp_path)
    lst = tmp_path / "list.txt"
    lst.write_text("TST-100-SYN\n4NFCY\n", encoding="utf-8")
    monkeypatch.setattr(batch, "_live_loader", lambda: (_loader(), None))
    assert main(["--sap-folder", str(f), "--only", str(lst), "--out", str(tmp_path / "o")]) == 0
    ws = load_workbook(next((tmp_path / "o").glob("Batch */Batch_summary_*.xlsx")))["Batch summary"]
    assert ws.max_row == 4 + 2
    monkeypatch.setenv("BOMCOMPARE_LOG_DIR", str(tmp_path / "app"))
    assert controller.load_only_text() == ""
    controller.save_only_text("2N.2Q\n\n2n.2q\n4NFCY\n")
    assert controller.load_only_text() == "2N.2Q\n4NFCY\n"
    opts = controller.build_batch_options(controller.FormValues(sap_file=str(f), only_text=controller.load_only_text()))
    assert opts.only == ["2N.2Q", "4NFCY"]
    controller.save_only_text("")  # Clear
    assert controller.load_only_text() == ""
    assert controller.build_batch_options(controller.FormValues(sap_file=str(f))).only is None
