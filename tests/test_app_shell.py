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
    monkeypatch.setattr(macola_sql, "read_config",
                        lambda *a, **k: {"server": "S", "database": "DB1", "source": "built-in"})
    monkeypatch.setattr(macola_sql, "connect", lambda cfg=None: conn)
    b = startup.check_macola()
    assert b.ok and "DOMAIN\\test.user" in b.text and "DB1" in b.text and "read-only" in b.text
    assert "Settings: built-in" in b.text
    assert conn.closed and conn.cur.sql.strip().upper().startswith("SELECT")


def test_banner_shows_built_in_settings_without_config(monkeypatch, macola_sql, tmp_path):
    """No config.local.ini anywhere: built-in BITZERSQL / 010 is used and the banner says so."""
    monkeypatch.setattr(macola_sql, "_config_places", lambda: [tmp_path])
    seen = {}
    monkeypatch.setattr(macola_sql, "connect", lambda cfg=None: seen.update(cfg or {}) or FakeConn())
    b = startup.check_macola()
    assert b.ok and "BITZERSQL / 010" in b.text and "Settings: built-in" in b.text
    assert seen["server"] == "BITZERSQL" and seen["database"] == "010"


def test_banner_shows_config_local_ini_when_it_overrides(monkeypatch, macola_sql, tmp_path):
    (tmp_path / "config.local.ini").write_text("[macola]\nserver = NEWSQL\n", encoding="utf-8")
    monkeypatch.setattr(macola_sql, "_config_places", lambda: [tmp_path])
    monkeypatch.setattr(macola_sql, "connect", lambda cfg=None: FakeConn())
    b = startup.check_macola()
    assert b.ok and "NEWSQL / 010" in b.text and "Settings: config.local.ini" in b.text


def test_red_banner_when_no_driver(monkeypatch, macola_sql, tmp_path):
    monkeypatch.setattr(macola_sql, "_config_places", lambda: [tmp_path])
    monkeypatch.setattr(macola_sql, "installed_drivers", lambda: ["Microsoft Access Driver (*.mdb, *.accdb)"])
    monkeypatch.setitem(__import__("sys").modules, "pyodbc", object())
    b = startup.check_macola()
    assert not b.ok and "No SQL Server driver found" in b.text and "Ask IT" in b.text
    assert "Settings: built-in" in b.text


def test_red_banner_cannot_reach_server(monkeypatch, macola_sql):
    monkeypatch.setattr(macola_sql, "read_config",
                        lambda *a, **k: {"server": "BITZERSQL", "database": "010", "source": "built-in"})

    def fail(cfg=None):
        raise RuntimeError("('08001', '[08001] [Microsoft][ODBC Driver 18 for SQL Server]Named Pipes Provider: "
                           "Could not open a connection to SQL Server [53].')")

    monkeypatch.setattr(macola_sql, "connect", fail)
    b = startup.check_macola()
    assert not b.ok and "Can't reach the Macola server BITZERSQL" in b.text and "VPN" in b.text


def test_red_banner_no_read_access(monkeypatch, macola_sql):
    monkeypatch.setattr(macola_sql, "read_config",
                        lambda *a, **k: {"server": "BITZERSQL", "database": "010", "source": "built-in"})

    def fail(cfg=None):
        raise RuntimeError("('42000', '[42000] Cannot open database \"010\" requested by the login. "
                           "The login failed. (4060)')")

    monkeypatch.setattr(macola_sql, "connect", fail)
    b = startup.check_macola()
    assert not b.ok and "Ask IT to give your Windows login read access to Macola database 010" in b.text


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
    assert not b.ok and "Can't reach the Macola server S" in b.text and "Settings: built-in" in b.text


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
    assert any(p.startswith("config.local.ini must not be in the zip") for p in problems)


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
    assert style.BANNER_COLORS[True][0] == style.BANNER_OK_BG and style.BANNER_COLORS[False][0] == style.BANNER_BAD_BG
    assert style.FALLBACK_FONT == "Arial"
    src = (ROOT / "src" / "bom_compare" / "ui" / "form.py").read_text(encoding="utf-8")
    assert "Segoe UI" not in src and "style.apply(master)" in src


def test_exe_gets_version_info(tmp_path):
    build = _load("build")
    text = build.make_version_file(tmp_path / "v.txt", version="0.9.0").read_text(encoding="utf-8")
    assert "StringStruct('CompanyName', 'BITZER US')" in text
    assert "StringStruct('ProductName', 'BOM Comparison Tool')" in text
    assert "filevers=(0, 9, 0, 0)" in text
    assert "--version-file" in build.pyinstaller_args()


def test_release_is_built_in_actions_only():
    assert not (ROOT / "packaging" / "build_release.py").exists()
    wf = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "name: BOMCompare-windows\n" in wf and 'tags: ["v*"]' in wf
    assert "gh release create" in wf and "--latest" in wf and 'BOMCompare_$ver.zip' in wf


def test_app_uses_no_ctypes():
    import ast

    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert not any(a.name.split(".")[0] == "ctypes" for a in node.names), path
            if isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "ctypes", path
