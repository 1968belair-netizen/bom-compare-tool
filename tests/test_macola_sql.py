import datetime as dt
from pathlib import Path

import pytest

import synthetic_boms as syn
from bom_compare import macola_sql
from bom_compare.macola_sql import (
    MacolaConfigError, NotReadOnlyError, assert_read_only, connection_string, like_prefix, load_model,
    read_config, search_models, sql_text,
)

REPO = Path(__file__).resolve().parents[1]


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.description = None
        self._rows = []

    def execute(self, sql, params):
        self.conn.executed.append((sql, list(params)))
        frame = self.conn.result
        self.description = [(c, None, None, None, None, None, None) for c in frame.columns]
        self._rows = [tuple(r) for r in frame.itertuples(index=False)]

    def fetchall(self):
        return self._rows


class FakeConnection:
    def __init__(self, result):
        self.result = result
        self.executed = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):  # never called by the tool
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_shipped_queries_pass_the_read_only_guard():
    for name in (macola_sql.SEARCH_SQL, macola_sql.EXPLOSION_SQL):
        assert_read_only((REPO / "sql" / name).read_text(encoding="utf-8"))
        assert sql_text(name)


@pytest.mark.parametrize("sql", [
    "UPDATE bmprdstr_sql SET qty_per_par = 0",
    "SELECT 1; DELETE FROM imitmidx_sql",
    "WITH x AS (SELECT 1 a) SELECT * INTO new_table FROM x",
    "EXEC sp_who",
    "select * from t; drop table t",
    "-- SELECT\nINSERT INTO t VALUES (1)",
    "MERGE t USING s ON 1=1 WHEN MATCHED THEN DELETE",
])
def test_guard_rejects_writes(sql):
    with pytest.raises(NotReadOnlyError):
        assert_read_only(sql)


def test_guard_ignores_keywords_in_comments_and_strings():
    assert_read_only("/* never UPDATE */ SELECT 'DELETE me' AS x -- DROP\n")


def test_search_models_uses_escaped_prefix():
    import pandas as pd
    conn = FakeConnection(pd.DataFrame([
        ["4HTE-15-2NU-0K", "COMPRESSOR", "4HTE-15K", "M10", "A"],
        ["4HTE-20-2NU-0K", "COMPRESSOR", "", "M10", "A"],
    ], columns=["model", "desc_1", "desc_2", "prod_cat", "item_activity_cd"]))
    found = search_models("4hte", connection=conn)
    assert found == [("4HTE-15-2NU-0K", "COMPRESSOR 4HTE-15K"), ("4HTE-20-2NU-0K", "COMPRESSOR")]
    sql, params = conn.executed[0]
    assert params == ["4HTE%"]
    assert "LIKE ? ESCAPE" in sql
    assert conn.commits == 0 and conn.rollbacks == 1


def test_like_prefix_escapes_wildcards():
    assert like_prefix(" 4_H%[ ") == "4\\_H\\%\\[%"
    with pytest.raises(ValueError):
        search_models("  ", connection=FakeConnection(None))


def test_load_model_passes_model_and_as_of():
    conn = FakeConnection(syn.macola_query_result())
    bom = load_model(syn.MACOLA_MODEL, as_of="2026-12-03", connection=conn)
    sql, params = conn.executed[0]
    assert params == [syn.MACOLA_MODEL, "20261203"]
    assert all(isinstance(p, str) for p in params)  # legacy driver can't bind dates
    assert "bmprdstr_sql" in sql
    assert bom.model == syn.MACOLA_MODEL and bom.as_of == dt.date(2026, 12, 3)
    assert len(bom.lines) == len(syn.macola_query_result())
    assert bom.warnings == []
    assert conn.commits == 0


def test_load_model_defaults_to_today_and_warns_when_empty():
    conn = FakeConnection(syn.macola_query_result().iloc[0:0])
    bom = load_model("NOPE", connection=conn)
    assert conn.executed[0][1] == ["NOPE", dt.date.today().strftime("%Y%m%d")]
    assert any("no BOM lines" in w for w in bom.warnings)


def _no_config_anywhere(monkeypatch, tmp_path):
    """Point the config search at an empty folder, so the built-in defaults apply."""
    monkeypatch.setattr(macola_sql, "_config_places", lambda: [tmp_path])


def test_defaults_used_when_no_config_exists(monkeypatch, tmp_path):
    _no_config_anywhere(monkeypatch, tmp_path)
    cfg = read_config()
    assert cfg["server"] == "BITZERSQL" and cfg["database"] == "010"
    assert cfg["source"] == "built-in" and "driver" not in cfg
    cs = connection_string({**cfg, "driver": "ODBC Driver 17 for SQL Server"})
    assert "SERVER=BITZERSQL;DATABASE=010;" in cs
    assert "Trusted_Connection=yes" in cs and "ApplicationIntent=ReadOnly" in cs
    assert "UID" not in cs.upper().replace("GUID", "") and "PWD" not in cs.upper()


def test_config_local_ini_overrides_defaults(monkeypatch, tmp_path):
    (tmp_path / "config.local.ini").write_text("[macola]\nserver = OTHERSQL\\INST\n", encoding="utf-8")
    _no_config_anywhere(monkeypatch, tmp_path)
    cfg = read_config()
    assert cfg["server"] == "OTHERSQL\\INST" and cfg["database"] == "010"  # database stays built-in
    assert cfg["source"] == "config.local.ini" and cfg["config_path"].endswith("config.local.ini")
    lines = dict(macola_sql.settings_lines(cfg))
    assert lines["Macola settings"].startswith("config.local.ini") and lines["Macola server"] == "OTHERSQL\\INST"


def test_example_config_and_empty_files_fall_back_to_defaults(tmp_path):
    ini = tmp_path / "config.local.ini"
    ini.write_text((REPO / "config.example.ini").read_text(encoding="utf-8"), encoding="utf-8")
    assert read_config(ini)["source"] == "built-in"  # example has only commented-out values
    ini.write_text("[macola]\nserver = YOUR_SQL_SERVER\n", encoding="utf-8")
    assert read_config(ini)["server"] == "BITZERSQL"
    ini.write_text("[other]\nx = 1\n", encoding="utf-8")
    assert read_config(ini)["source"] == "built-in"
    assert read_config(tmp_path / "missing.ini")["source"] == "built-in"
    ini.write_text("not an ini file", encoding="utf-8")
    with pytest.raises(MacolaConfigError, match="built-in"):
        read_config(ini)


def test_config_is_found_next_to_the_exe(monkeypatch, tmp_path):
    exe_dir = tmp_path / "BOMCompare"
    exe_dir.mkdir()
    (exe_dir / "config.local.ini").write_text("[macola]\ndatabase = 020\n", encoding="utf-8")
    monkeypatch.setattr(macola_sql.sys, "frozen", True, raising=False)
    monkeypatch.setattr(macola_sql.sys, "executable", str(exe_dir / "BOMCompare.exe"))
    assert macola_sql._config_places()[0] == exe_dir
    assert macola_sql.find_config() == exe_dir / "config.local.ini"
    assert read_config()["database"] == "020"


def test_driver_pick_prefers_newest():
    pick = macola_sql.pick_driver
    every = ["SQL Server", "ODBC Driver 13 for SQL Server", "ODBC Driver 18 for SQL Server",
             "ODBC Driver 17 for SQL Server", "Microsoft Access Driver (*.mdb, *.accdb)"]
    assert pick(every) == "ODBC Driver 18 for SQL Server"
    assert pick(["SQL Server", "ODBC Driver 17 for SQL Server", "ODBC Driver 13 for SQL Server"]) \
        == "ODBC Driver 17 for SQL Server"
    assert pick(["SQL Server", "ODBC Driver 13 for SQL Server"]) == "ODBC Driver 13 for SQL Server"
    assert pick(["Microsoft Excel Driver (*.xls)", "SQL Server"]) == "SQL Server"
    # a driver named in config.local.ini wins when it is installed, else the newest is used
    assert pick(every, wanted="ODBC Driver 17 for SQL Server") == "ODBC Driver 17 for SQL Server"
    assert pick(["SQL Server"], wanted="ODBC Driver 17 for SQL Server") == "SQL Server"


def test_no_driver_is_a_plain_error():
    with pytest.raises(macola_sql.NoDriverError, match="No SQL Server driver found"):
        macola_sql.pick_driver(["Microsoft Access Driver (*.mdb, *.accdb)"])
    with pytest.raises(macola_sql.NoDriverError):
        macola_sql.pick_driver([])


def test_driver_18_trusts_the_internal_server_certificate():
    cfg = {"server": "BITZERSQL", "database": "010"}
    cs18 = connection_string({**cfg, "driver": "ODBC Driver 18 for SQL Server"})
    assert "DRIVER={ODBC Driver 18 for SQL Server}" in cs18
    assert "Encrypt=yes;" in cs18 and "TrustServerCertificate=yes;" in cs18
    for older in ("ODBC Driver 17 for SQL Server", "SQL Server"):
        cs = connection_string({**cfg, "driver": older})
        assert "Encrypt" not in cs and "TrustServerCertificate" not in cs


def test_connect_uses_picked_driver_and_reports_it(monkeypatch, tmp_path):
    """Mocked pyodbc: connect() picks the driver, opens read-only, and tells the caller which driver."""
    import sys
    import types

    seen = {}
    fake = types.SimpleNamespace(
        drivers=lambda: ["SQL Server", "ODBC Driver 17 for SQL Server"],
        connect=lambda cs, **kw: seen.update(cs=cs, **kw) or "CONN",
    )
    monkeypatch.setitem(sys.modules, "pyodbc", fake)
    _no_config_anywhere(monkeypatch, tmp_path)
    cfg = read_config()
    assert macola_sql.connect(cfg) == "CONN"
    assert cfg["driver"] == "ODBC Driver 17 for SQL Server"
    assert "DRIVER={ODBC Driver 17 for SQL Server};SERVER=BITZERSQL;DATABASE=010;" in seen["cs"]
    assert seen["readonly"] is True and seen["autocommit"] is False
    assert dict(macola_sql.settings_lines(cfg))["ODBC driver"] == "ODBC Driver 17 for SQL Server"


def test_connection_failures_become_plain_sentences():
    reason = macola_sql.plain_reason
    cfg = {"server": "BITZERSQL", "database": "010", "driver": "ODBC Driver 17 for SQL Server"}
    net = RuntimeError("('08001', '[08001] [Microsoft][ODBC Driver 17 for SQL Server]TCP Provider: "
                       "No such host is known. (11001)')")
    assert "Can't reach the Macola server BITZERSQL" in reason(net, cfg) and "VPN" in reason(net, cfg)
    assert "VPN" in reason(RuntimeError("('HYT00', '[HYT00] Login timeout expired (0)')"), cfg)
    login = RuntimeError("('28000', \"[28000] Login failed for user 'DOMAIN\\\\x'. (18456)\")")
    assert reason(login, cfg) == ("Your Windows login has no read access to Macola database 010. "
                                  "Ask IT to give your Windows login read access to Macola database 010.")
    db = RuntimeError("('42000', '[42000] Cannot open database \"010\" requested by the login. (4060)')")
    assert "Ask IT to give your Windows login read access to Macola database 010" in reason(db, cfg)
    drv = RuntimeError("('IM002', '[IM002] Data source name not found and no default driver specified')")
    assert "No SQL Server driver found" in reason(drv, cfg)


def test_live_query_failure_is_plain_error(monkeypatch):
    def fail(cfg=None):
        raise RuntimeError("('08001', '[08001] TCP Provider: No such host is known.')")

    monkeypatch.setattr(macola_sql, "connect", fail)
    with pytest.raises(macola_sql.MacolaUnavailableError, match="BITZER network or VPN"):
        search_models("4HTE", cfg={"server": "BITZERSQL", "database": "010"})


def test_no_writes_or_credentials_in_source():
    src = (REPO / "src" / "bom_compare" / "macola_sql.py").read_text(encoding="utf-8")
    assert ".commit(" not in src
    assert "subprocess" not in src
    assert "PWD=" not in src.upper() and "UID=" not in src.upper()
