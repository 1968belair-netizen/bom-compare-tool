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
