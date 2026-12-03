"""Package D: form logic, worker thread, self-test, no-subprocess rule, packaging args.

Widget tests run only where tkinter and a display exist (Windows CI does);
everything else runs anywhere.
"""

import datetime as dt
import importlib.util
import os
import sys
from pathlib import Path

import pytest

import synthetic_boms as syn
from bom_compare.ui import backend, controller
from bom_compare.ui.app import main as app_main
from bom_compare.ui.selftest import run_self_test

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def files(tmp_path):
    sap = tmp_path / syn.SAP_FILE_NAME
    syn.sap_rawdata().to_excel(sap, sheet_name="RawData", index=False)
    mac = tmp_path / f"{syn.MACOLA_MODEL}.csv"
    syn.macola_query_result().to_csv(mac, index=False)
    return sap, mac


def _values(sap, mac, tmp_path, **kw):
    v = controller.FormValues(source=controller.SOURCE_FILE, macola_file=str(mac), sap_file=str(sap),
                              out_folder=str(tmp_path / "out"))
    for k, val in kw.items():
        setattr(v, k, val)
    return v


# ---------------------------------------------------------------- no subprocess (acceptance D.3)

BANNED_MODULES = {"subprocess", "multiprocessing", "pty", "asyncio.subprocess"}
BANNED_OS_CALLS = {"system", "popen", "spawnl", "spawnle", "spawnlp", "spawnv", "spawnve", "spawnvp",
                   "execl", "execle", "execlp", "execv", "execve", "execvp", "posix_spawn", "fork"}


def _process_calls(path: Path) -> list[str]:
    """Imports of process modules and os.system/popen/spawn/exec calls (code only, not comments)."""
    import ast

    label = path.relative_to(ROOT) if ROOT in path.parents else path.name
    hits = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
            if node.module == "os":
                names += [f"os.{a.name}" for a in node.names if a.name in BANNED_OS_CALLS]
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
              and node.value.id == "os" and node.attr in BANNED_OS_CALLS):
            names = [f"os.{node.attr}"]
        for n in names:
            if n.split(".")[0] in BANNED_MODULES or n in BANNED_MODULES or n.startswith("os."):
                hits.append(f"{label}:{node.lineno}: {n}")
    return hits


def test_no_subprocess_in_src():
    hits = []
    for folder in ("src", "packaging"):
        for path in (ROOT / folder).rglob("*.py"):
            hits += _process_calls(path)
    assert not hits, "process-starting code found (SentinelOne rule):\n" + "\n".join(hits)


def test_process_check_catches_subprocess(tmp_path):
    bad = tmp_path / "probe.py"
    bad.write_text("import subprocess\nimport os\nos.system('x')\n# subprocess in a comment is fine\n",
                   encoding="utf-8")
    assert len(_process_calls(bad)) == 2


# ---------------------------------------------------------------- build_options

def test_build_options_file_source(files, tmp_path):
    sap, mac = files
    now = dt.datetime(2026, 12, 3, 10, 30, 0)
    opts = controller.build_options(_values(sap, mac, tmp_path, as_of="2026-11-30", order_qty="2,5"), now=now)
    assert opts.sap_file == sap and opts.macola_file == mac and opts.live_model is None
    assert opts.as_of == dt.date(2026, 11, 30)
    assert opts.order_qty == 2.5
    assert opts.out == tmp_path / "out" / f"BOM_compare_{syn.MACOLA_MODEL}_20261203_103000.xlsx"


def test_blank_as_of_means_today(files, tmp_path):
    sap, mac = files
    assert controller.build_options(_values(sap, mac, tmp_path, as_of="")).as_of == dt.date.today()


def test_live_source_needs_a_picked_model(files, tmp_path):
    sap, mac = files
    with pytest.raises(controller.InputError, match="pick one"):
        controller.build_options(_values(sap, mac, tmp_path, source=controller.SOURCE_LIVE))
    opts = controller.build_options(_values(sap, mac, tmp_path, source=controller.SOURCE_LIVE,
                                            live_model="4HTE-15"))
    assert opts.live_model == "4HTE-15" and opts.macola_file is None


@pytest.mark.parametrize("change, message", [
    ({"sap_file": ""}, "Choose the SAP export"),
    ({"sap_file": "C:/nope/missing.xlsx"}, "not found"),
    ({"as_of": "12/03/2026"}, "YYYY-MM-DD"),
    ({"order_qty": "abc"}, "not a number"),
    ({"order_qty": "0"}, "more than 0"),
    ({"macola_file": ""}, "Choose the Macola file"),
])
def test_input_errors_are_plain(files, tmp_path, change, message):
    sap, mac = files
    with pytest.raises(controller.InputError, match=message):
        controller.build_options(_values(sap, mac, tmp_path, **change))


def test_wrong_file_type(files, tmp_path):
    sap, mac = files
    with pytest.raises(controller.InputError, match="must be"):
        controller.build_options(_values(sap, mac, tmp_path, sap_file=str(mac)))


def test_safe_name():
    assert controller.safe_name("4HTE-15/2NU 0K") == "4HTE-15_2NU_0K"


# ---------------------------------------------------------------- worker (acceptance D.2)

def test_worker_runs_pipeline_off_thread(files, tmp_path):
    sap, mac = files
    opts = controller.build_options(_values(sap, mac, tmp_path))
    w = controller.Worker()
    w.start(backend.run, opts)
    w.join(timeout=120)
    msg = w.messages.get_nowait()
    while msg.kind == "progress":
        msg = w.messages.get_nowait()
    assert msg.kind == "done", msg.payload
    assert Path(msg.payload).is_file()


def test_worker_turns_errors_into_messages():
    def boom():
        raise PermissionError("report.xlsx is locked")

    w = controller.Worker()
    w.start(boom)
    w.join(timeout=10)
    msg = w.messages.get_nowait()
    assert msg.kind == "error"
    short, tb = msg.payload
    assert "Is it open in Excel" in short and "PermissionError" in tb


def test_worker_refuses_second_job_while_busy():
    import threading

    gate = threading.Event()
    w = controller.Worker()
    w.start(gate.wait)
    with pytest.raises(RuntimeError):
        w.start(gate.wait)
    gate.set()
    w.join(timeout=10)


def test_live_search_unreachable_is_a_plain_error(monkeypatch, tmp_path):
    """No config.local.ini needed; a network failure is a plain message for the form. Never touches a server."""
    from bom_compare import macola_sql

    monkeypatch.setattr(macola_sql, "_config_places", lambda: [tmp_path])

    def fail(cfg=None):
        assert cfg["server"] == "BITZERSQL" and cfg["source"] == "built-in"
        raise RuntimeError("('08001', '[08001] TCP Provider: No such host is known.')")

    monkeypatch.setattr(macola_sql, "connect", fail)
    w = controller.Worker()
    w.start(backend.search_models, "4HTE")
    w.join(timeout=30)
    msg = w.messages.get_nowait()
    assert msg.kind == "error"
    assert msg.payload[0].startswith("Can't reach the Macola server BITZERSQL")


def test_form_uses_the_real_pipeline():
    assert backend.PIPELINE_IS_STUB is False and backend.RunOptions.__module__ == "bom_compare.pipeline"


def test_run_options_has_contract_fields():
    fields = set(backend.RunOptions.__dataclass_fields__)
    assert {"sap_file", "macola_file", "live_model", "as_of", "previous_report",
            "order_qty", "tolerance", "out"} <= fields


# ---------------------------------------------------------------- self-test (acceptance D.4)

def test_self_test_passes(tmp_path):
    ok, log = run_self_test(tmp_path)
    assert ok, "\n".join(log)
    assert (tmp_path / "self_test.log").read_text(encoding="utf-8").strip().endswith("PASSED")


def test_cli_self_test_exit_code(tmp_path):
    assert app_main(["--self-test", "--out", str(tmp_path)]) == 0


# ---------------------------------------------------------------- packaging

def _load_build():
    spec = importlib.util.spec_from_file_location("pkg_build", ROOT / "packaging" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_packaging_is_one_folder():
    args = _load_build().pyinstaller_args()
    assert "--onedir" in args and "--onefile" not in args and "--noupx" in args
    assert "synthetic_boms" in args and "pyodbc" in args
    if (ROOT / "sql").is_dir():
        assert any(a.endswith(f"{os.pathsep}sql") for a in args), "sql/ must be bundled for macola_sql"


def test_build_workflow_smoke_tests_the_exe():
    text = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "windows-latest" in text and "--self-test" in text and "upload-artifact" in text


# ---------------------------------------------------------------- widgets (Windows CI)

def _tk_root():
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display: {exc}")
    root.withdraw()
    return root


def test_form_builds_and_validates(files, tmp_path):
    root = _tk_root()
    try:
        from bom_compare.ui.form import BomCompareForm

        form = BomCompareForm(root, check_on_start=False)
        assert form.header.winfo_children(), "header band with logo and title"
        form.source.set(controller.SOURCE_FILE)
        form._on_source_change()
        form.on_compare()  # nothing chosen: shows a message, no crash, no job
        assert "Choose the SAP export" in form.status.get()
        assert not form.worker.busy
        sap, mac = files
        form.sap_file.set(str(sap))
        form.macola_file.set(str(mac))
        form.out_folder.set(str(tmp_path / "out"))
        form.on_compare()
        form.worker.join(timeout=120)
        for _ in range(100):
            root.update()
            if form._job is None:
                break
            root.after(50)
        assert form._last_output is not None and form._last_output.is_file(), form.status.get()
        assert str(form.b_open.cget("state")) == "normal"
    finally:
        root.destroy()


@pytest.mark.skipif(sys.platform != "win32", reason="Explorer only on Windows")
def test_open_folder_uses_startfile(monkeypatch, tmp_path):
    import os

    seen = []
    monkeypatch.setattr(os, "startfile", lambda p: seen.append(p))
    controller.open_folder(tmp_path)
    assert seen == [str(tmp_path)]


def test_live_model_goes_through_macola_sql(files, tmp_path, monkeypatch):
    """Live source: the run asks macola_sql.load_model for the model and as-of date (fake connection)."""
    macola_sql = pytest.importorskip("bom_compare.macola_sql")
    from bom_compare.macola_loader import load_macola_frame

    seen = {}

    def fake_load_model(model, as_of=None, **_kw):
        seen.update(model=model, as_of=as_of)
        return load_macola_frame(syn.macola_query_result(), model=model, as_of=as_of)

    monkeypatch.setattr(macola_sql, "load_model", fake_load_model)
    sap, mac = files
    opts = controller.build_options(_values(sap, mac, tmp_path, source=controller.SOURCE_LIVE,
                                            live_model=syn.MACOLA_MODEL, as_of="2026-11-30"))
    out = backend.run(opts)
    assert Path(out).is_file()
    assert seen == {"model": syn.MACOLA_MODEL, "as_of": dt.date(2026, 11, 30)}


def test_progress_messages_reach_the_queue():
    w = controller.Worker()

    def job():
        w.progress("Loading SAP")
        return "ok"

    w.start(job)
    w.join(timeout=10)
    kinds = [w.messages.get_nowait() for _ in range(2)]
    assert [(m.kind, m.payload) for m in kinds] == [("progress", "Loading SAP"), ("done", "ok")]


def test_attach_progress_only_when_supported():
    from dataclasses import dataclass

    @dataclass
    class Plain:
        x: int = 0

    p = Plain()
    controller.attach_progress(p, print)
    assert not hasattr(p, "progress")


def test_pipeline_errors_shown_plainly():
    from bom_compare.pipeline import PipelineError

    assert controller.friendly_error(PipelineError("Close the report in Excel.")) == "Close the report in Excel."


def test_blank_order_qty_defers_to_pipeline(files, tmp_path):
    sap, mac = files
    opts = controller.build_options(_values(sap, mac, tmp_path, order_qty=""))
    default = backend.RunOptions.__dataclass_fields__["order_qty"].default
    assert opts.order_qty == (None if default is None else 1.0)
    assert controller.build_options(_values(sap, mac, tmp_path, order_qty="3")).order_qty == 3.0
