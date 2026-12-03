"""RMA Tools-style shell: log and crash files next to the exe, Macola banner, release packaging.

Synthetic only: the banner tests use a fake macola_sql; nothing connects to a server.
"""

import datetime as dt
import importlib.util
import re
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from bom_compare.ui import appfiles, startup

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "packaging" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "packaging"))
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- log and crash files

def test_files_sit_next_to_the_exe_when_frozen(monkeypatch, tmp_path):
    monkeypatch.delenv("BOMCOMPARE_LOG_DIR", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "BOMCompare.exe"))
    assert appfiles.app_dir() == tmp_path.resolve()


def test_source_run_logs_into_gitignored_local(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("BOMCOMPARE_LOG_DIR", raising=False)
    assert appfiles.app_dir() == ROOT / "local"


def test_log_dir_override(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("BOMCOMPARE_LOG_DIR", str(tmp_path))
    assert appfiles.app_dir() == tmp_path


def test_test_run_leaves_local_alone():
    """Every test runs with logs in tmp (conftest); nothing may land in the repo's local\\ folder."""
    import os

    assert os.environ.get("BOMCOMPARE_LOG_DIR")
    assert appfiles.app_dir() != ROOT / "local"


def test_log_file_written(tmp_path):
    path = appfiles.setup_logging(tmp_path)
    appfiles.log_startup("9.9.9")
    for h in appfiles.log.handlers:
        h.flush()
    text = path.read_text(encoding="utf-8")
    assert path.name == "bomcompare_log.txt" and "BOMCompare 9.9.9 started by" in text


def test_crash_file_and_message(tmp_path):
    appfiles.setup_logging(tmp_path)
    shown = []
    old_hook, old_thread_hook = sys.excepthook, threading.excepthook
    try:
        appfiles.install_crash_handlers(show=shown.append, folder=tmp_path)
        try:
            raise ValueError("synthetic boom")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        t = threading.Thread(target=lambda: 1 / 0)
        t.start()
        t.join()
    finally:
        sys.excepthook, threading.excepthook = old_hook, old_thread_hook
    crash = (tmp_path / "bomcompare_crash.txt").read_text(encoding="utf-8")
    assert "ValueError: synthetic boom" in crash and "ZeroDivisionError" in crash
    assert len(shown) == 2 and "send that file" in shown[0] and "Jacob" in shown[0]


# ---------------------------------------------------------------- Macola banner

class FakeCursor:
    def __init__(self, login):
        self.login = login
        self.sql = None

    def execute(self, sql):
        self.sql = sql

    def fetchone(self):
        return (self.login,)


class FakeConn:
    def __init__(self, login="DOMAIN\\test.user"):
        self.cur = FakeCursor(login)
        self.closed = False

    def cursor(self):
        return self.cur

    def close(self):
        self.closed = True


@pytest.fixture
def macola_sql():
    return pytest.importorskip("bom_compare.macola_sql")


def test_green_banner_shows_login(monkeypatch, macola_sql):
    conn = FakeConn()
    monkeypatch.setattr(macola_sql, "read_config", lambda *a, **k: {"server": "S", "database": "DB1"})
    monkeypatch.setattr(macola_sql, "connect", lambda cfg=None: conn)
    b = startup.check_macola()
    assert b.ok and "DOMAIN\\test.user" in b.text and "DB1" in b.text and "read-only" in b.text
    assert conn.closed and conn.cur.sql.strip().upper().startswith("SELECT")


def test_red_banner_without_config(monkeypatch, macola_sql):
    monkeypatch.setattr(macola_sql, "find_config", lambda *a, **k: None)
    b = startup.check_macola()
    assert not b.ok and "config.local.ini not found" in b.text


def test_red_banner_names_missing_driver(monkeypatch, macola_sql):
    monkeypatch.setattr(macola_sql, "read_config",
                        lambda *a, **k: {"server": "S", "database": "DB1", "driver": "ODBC Driver 17 for SQL Server"})

    def fail(cfg=None):
        raise RuntimeError("('IM002', '[IM002] Data source name not found and no default driver specified')")

    monkeypatch.setattr(macola_sql, "connect", fail)
    b = startup.check_macola()
    assert not b.ok and "ODBC Driver 17" in b.text and "Ask IT" in b.text


def test_red_banner_on_unreachable_server(monkeypatch, macola_sql):
    monkeypatch.setattr(macola_sql, "read_config", lambda *a, **k: {"server": "S", "database": "DB1"})

    def fail(cfg=None):
        raise RuntimeError("Login timeout expired")

    monkeypatch.setattr(macola_sql, "connect", fail)
    b = startup.check_macola()
    assert not b.ok and "Login timeout expired" in b.text


# ---------------------------------------------------------------- shipped files

def test_sop_uses_exactly_the_screenshots_we_take():
    shots = _load("make_screenshots").SHOTS
    sop = (ROOT / "packaging" / "sop" / "SOP_BOMCompare.html").read_text(encoding="utf-8")
    used = {Path(s).name for s in re.findall(r'src="images/([^"]+)"', sop)}
    assert used == set(shots)


def test_readme_has_rma_sections_and_safety():
    text = (ROOT / "packaging" / "README_BOMCompare.txt").read_text(encoding="utf-8")
    for heading in ("WHAT IT DOES", "SAFETY", "INSTALL", "USING IT", "TROUBLESHOOTING", "UPDATING", "CONTACT"):
        assert heading in text
    assert "never writes to Macola" in text and "never writes to SAP" in text
    assert "last lines of bomcompare_log.txt".lower() in text.lower()
    assert "Unblock" in text and "Run anyway" in text


def test_folder_check_flags_problems(tmp_path):
    check = _load("check_folder").check
    folder = tmp_path / "BOMCompare"
    folder.mkdir()
    (folder / "SOP_BOMCompare.html").write_text('<img src="images/x.png">', encoding="utf-8")
    (folder / "config.local.ini").write_text("[macola]\n", encoding="utf-8")
    problems = check(folder, expect_config=False)
    assert "missing BOMCompare.exe" in problems
    assert "SOP image missing: images/x.png" in problems
    assert "config.local.ini must not be in the test build" in problems
    assert "config.local.ini missing (release build needs it)" in check(tmp_path / "empty", expect_config=True)


# ---------------------------------------------------------------- release build (laptop)

def test_release_zip_name_and_layout(tmp_path):
    rel = _load("build_release")
    folder = tmp_path / "dist" / "BOMCompare"
    (folder / "_internal").mkdir(parents=True)
    (folder / "BOMCompare.exe").write_bytes(b"fake")
    z = rel.zip_folder(folder, out_dir=tmp_path / "output", today=dt.date(2026, 12, 3))
    assert z.name == "BOMCompare_20261203.zip"
    with zipfile.ZipFile(z) as zf:
        assert "BOMCompare/BOMCompare.exe" in zf.namelist()


def test_release_refuses_missing_or_placeholder_config(tmp_path):
    rel = _load("build_release")
    with pytest.raises(SystemExit, match="not found"):
        rel.check_config(tmp_path / "config.local.ini")
    cfg = tmp_path / "config.local.ini"
    cfg.write_text("[macola]\nserver = YOUR_SQL_SERVER\ndatabase = YOUR_DATABASE\n", encoding="utf-8")
    with pytest.raises(Exception, match="server"):
        rel.check_config(cfg)


def test_release_outputs_are_gitignored():
    _load("build_release").check_ignored()


def test_release_script_never_uploads():
    """No network or git modules in the release script: the zip stays on the laptop."""
    import ast

    tree = ast.parse((ROOT / "packaging" / "build_release.py").read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    assert not mods & {"requests", "urllib", "http", "socket", "ftplib", "smtplib", "git", "github", "subprocess"}


def test_screenshot_size_check():
    check = _load("make_screenshots").check_size
    check((800, 650), (800, 650), (800, 650), (790, 640))
    with pytest.raises(RuntimeError, match="client area"):
        check((820, 700), (900, 700), (900, 700), (900, 700))      # picture cropped
    with pytest.raises(RuntimeError, match="scaling"):
        check((1000, 875), (1000, 875), (800, 700), (800, 700))   # DPI mismatch
    with pytest.raises(RuntimeError, match="cut off"):
        check((820, 700), (820, 700), (820, 700), (900, 700))      # form wider than window


# ---------------------------------------------------------------- RMA Tools look (form)

def test_logo_is_bundled_and_used():
    from bom_compare.ui import style

    assert style.LOGO.is_file() and style.LOGO.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    args = _load("build").pyinstaller_args()
    assert any(a.endswith("bom_compare/ui/assets") and "assets" in a for a in args)
    assert "--icon" in args


def test_icon_built_from_logo(tmp_path):
    pytest.importorskip("PIL", reason="Pillow is a build-only dependency (requirements-build.txt)")
    icon = _load("build").make_icon(icon=tmp_path / "x.ico")
    assert icon.read_bytes()[:4] == b"\x00\x00\x01\x00"  # ICO header


def test_form_uses_tahoma_and_strong_status_colours():
    from bom_compare.ui import style

    assert style.FONT == "Tahoma" and style.SIZE >= 10
    assert style.BANNER_COLORS[True][0] == style.OK_GREEN and style.BANNER_COLORS[False][0] == style.ERROR_RED
    src = (ROOT / "src" / "bom_compare" / "ui" / "form.py").read_text(encoding="utf-8")
    assert "Segoe UI" not in src and "style.apply(master)" in src
