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
    assert params == [syn.MACOLA_MODEL, dt.date(2026, 12, 3)]
    assert "bmprdstr_sql" in sql
    assert bom.model == syn.MACOLA_MODEL and bom.as_of == dt.date(2026, 12, 3)
    assert len(bom.lines) == len(syn.macola_query_result())
    assert bom.warnings == []
    assert conn.commits == 0


def test_load_model_defaults_to_today_and_warns_when_empty():
    conn = FakeConnection(syn.macola_query_result().iloc[0:0])
    bom = load_model("NOPE", connection=conn)
    assert conn.executed[0][1] == ["NOPE", dt.date.today()]
    assert any("no BOM lines" in w for w in bom.warnings)


def test_config_read_and_connection_string(tmp_path):
    ini = tmp_path / "config.local.ini"
    ini.write_text("[macola]\nserver = SQLHOST\\INST\ndatabase = DB1\n", encoding="utf-8")
    cfg = read_config(ini)
    cs = connection_string(cfg)
    assert "Trusted_Connection=yes" in cs and "ApplicationIntent=ReadOnly" in cs
    assert "DRIVER={ODBC Driver 17 for SQL Server}" in cs
    assert "UID" not in cs.upper().replace("GUID", "") and "PWD" not in cs.upper()


def test_config_placeholders_rejected(tmp_path):
    ini = tmp_path / "config.local.ini"
    ini.write_text((REPO / "config.example.ini").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(MacolaConfigError):
        read_config(ini)
    with pytest.raises(MacolaConfigError):
        read_config(tmp_path / "missing.ini")


def test_no_server_names_or_writes_in_source():
    src = (REPO / "src" / "bom_compare" / "macola_sql.py").read_text(encoding="utf-8")
    assert "BITZERSQL" not in src.upper()
    assert ".commit(" not in src
    assert "subprocess" not in src
