"""Live Macola access: model search and BOM explosion. READ-ONLY.

- Runs only the two SELECT queries in `sql/` (macola_model_search.sql,
  macola_bom_explosion.sql). Every query text passes `assert_read_only()`
  before it is sent: one statement, starting with SELECT or WITH, no
  INSERT / UPDATE / DELETE / MERGE / EXEC / DDL keywords.
- The connection is opened with Windows authentication, `ApplicationIntent=ReadOnly`
  and pyodbc's `readonly=True` (SQL_MODE_READ_ONLY), autocommit off, and is
  rolled back and closed after each call; nothing is ever committed.
- Server and database come from `config.local.ini` (gitignored), section [macola].
  No server name lives in the repo.
- pyodbc is imported only when a real connection is opened, so tests and the
  rest of the tool run without it.

Contract (docs/status/parallel_plan.md, section 3):
    search_models(prefix) -> list[(model, description)]
    load_model(model, as_of=None) -> MacolaBom
Both take an optional `connection` (any DB-API object with cursor()) for tests.
"""

from __future__ import annotations

import configparser
import datetime as _dt
import re
import sys
from pathlib import Path

import pandas as pd

from .macola_loader import MacolaBom, load_macola_frame, to_date
from .normalize import to_text

CONFIG_NAME = "config.local.ini"
SEARCH_SQL = "macola_model_search.sql"
EXPLOSION_SQL = "macola_bom_explosion.sql"
DEFAULT_DRIVER = "ODBC Driver 17 for SQL Server"
PLACEHOLDER_VALUES = {"", "YOUR_SQL_SERVER", "YOUR_DATABASE"}

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|EXEC|EXECUTE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|DENY|"
    r"BACKUP|RESTORE|DBCC|SHUTDOWN|INTO|OPENROWSET|OPENQUERY|SP_\w+|XP_\w+)\b",
    re.IGNORECASE,
)


class MacolaConfigError(RuntimeError):
    """config.local.ini is missing or still has placeholder values."""


class NotReadOnlyError(RuntimeError):
    """A query text is not a single read-only SELECT."""


# ---------------------------------------------------------------- SQL files

def _candidate_sql_dirs(extra: str | None = None) -> list[Path]:
    dirs = []
    if extra:
        dirs.append(Path(extra))
    if getattr(sys, "frozen", False):  # PyInstaller one-folder build
        dirs.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "sql")
        dirs.append(Path(sys.executable).parent / "sql")
    dirs.append(Path(__file__).resolve().parents[2] / "sql")  # repo checkout
    dirs.append(Path.cwd() / "sql")
    return dirs


def sql_text(name: str, sql_dir: str | None = None) -> str:
    """Read a query from the sql/ folder and check it is read-only."""
    for d in _candidate_sql_dirs(sql_dir):
        path = d / name
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert_read_only(text)
            return text
    raise FileNotFoundError(f"{name} not found in: " + "; ".join(str(d) for d in _candidate_sql_dirs(sql_dir)))


def _strip_comments_and_strings(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def assert_read_only(sql: str) -> None:
    """Raise NotReadOnlyError unless `sql` is one SELECT (or WITH ... SELECT) statement."""
    body = _strip_comments_and_strings(sql).strip().rstrip(";").strip()
    if not re.match(r"^(SELECT|WITH)\b", body, re.IGNORECASE):
        raise NotReadOnlyError("Query must start with SELECT or WITH.")
    if ";" in body:
        raise NotReadOnlyError("Only one statement is allowed.")
    found = _FORBIDDEN.search(body)
    if found:
        raise NotReadOnlyError(f"Keyword not allowed in a read-only query: {found.group(0).upper()}")


# ---------------------------------------------------------------- config and connection

def find_config(path: str | Path | None = None) -> Path | None:
    if path:
        return Path(path)
    places = [Path.cwd()]
    if getattr(sys, "frozen", False):
        places.append(Path(sys.executable).parent)
    places.append(Path(__file__).resolve().parents[2])
    for p in places:
        if (p / CONFIG_NAME).is_file():
            return p / CONFIG_NAME
    return None


def read_config(path: str | Path | None = None) -> dict:
    """[macola] settings: server, database, driver, optional sql_dir and timeout."""
    found = find_config(path)
    if found is None or not found.is_file():
        raise MacolaConfigError(f"{CONFIG_NAME} not found. Copy config.example.ini to {CONFIG_NAME} "
                                "and fill in the Macola server and database.")
    parser = configparser.ConfigParser()
    parser.read(found, encoding="utf-8")
    if "macola" not in parser:
        raise MacolaConfigError(f"{found} has no [macola] section.")
    cfg = {k: v.strip() for k, v in parser["macola"].items()}
    for key in ("server", "database"):
        if cfg.get(key, "") in PLACEHOLDER_VALUES:
            raise MacolaConfigError(f"Set '{key}' in the [macola] section of {found}.")
    cfg.setdefault("driver", DEFAULT_DRIVER)
    return cfg


def connection_string(cfg: dict) -> str:
    """Windows authentication, read-only intent. No user name or password is ever used."""
    return (
        f"DRIVER={{{cfg.get('driver') or DEFAULT_DRIVER}}};"
        f"SERVER={cfg['server']};DATABASE={cfg['database']};"
        "Trusted_Connection=yes;ApplicationIntent=ReadOnly;"
    )


def connect(cfg: dict | None = None):
    """Open a read-only pyodbc connection from config.local.ini."""
    cfg = cfg or read_config()
    import pyodbc  # imported here so the rest of the tool works without it

    timeout = int(cfg.get("timeout", "15") or 15)
    return pyodbc.connect(connection_string(cfg), autocommit=False, readonly=True, timeout=timeout)


def _run(sql: str, params: list, connection=None, cfg: dict | None = None) -> pd.DataFrame:
    assert_read_only(sql)
    own = connection is None
    conn = connect(cfg) if own else connection
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        columns = [d[0] for d in cur.description]
        rows = [tuple(r) for r in cur.fetchall()]
        return pd.DataFrame(rows, columns=columns)
    finally:
        try:
            conn.rollback()  # nothing to undo; makes sure nothing is ever committed
        except Exception:  # noqa: BLE001 - some drivers/fakes don't support it
            pass
        if own:
            conn.close()


# ---------------------------------------------------------------- public API

def like_prefix(prefix: str) -> str:
    """'4HTE' -> '4HTE%' with LIKE wildcards escaped (ESCAPE '\\' in the query)."""
    text = to_text(prefix).upper()
    for ch in ("\\", "%", "_", "["):
        text = text.replace(ch, "\\" + ch)
    return text + "%"


def search_models(prefix: str, connection=None, cfg: dict | None = None,
                  sql_dir: str | None = None) -> list[tuple[str, str]]:
    """BOM parents starting with `prefix`: [(model as stored in Macola, description)]."""
    if not to_text(prefix):
        raise ValueError("Type at least one character of the model number.")
    cfg_dir = sql_dir or (cfg or {}).get("sql_dir")
    frame = _run(sql_text(SEARCH_SQL, cfg_dir), [like_prefix(prefix)], connection, cfg)
    out = []
    for _, r in frame.iterrows():
        desc = " ".join(x for x in (to_text(r.get("desc_1")), to_text(r.get("desc_2"))) if x)
        out.append((to_text(r["model"]), desc))
    return out


def load_model(model: str, as_of: _dt.date | str | None = None, connection=None, cfg: dict | None = None,
               sql_dir: str | None = None) -> MacolaBom:
    """Explode one Macola model for the as-of date (default today) and load it."""
    model = to_text(model)
    if not model:
        raise ValueError("No Macola model given.")
    as_of = to_date(as_of) if as_of is not None else _dt.date.today()
    cfg_dir = sql_dir or (cfg or {}).get("sql_dir")
    frame = _run(sql_text(EXPLOSION_SQL, cfg_dir), [model, as_of], connection, cfg)
    bom = load_macola_frame(frame, model=model, as_of=as_of)
    if frame.empty:
        bom.warnings.append(f"Macola returned no BOM lines for model {model}.")
    return bom
