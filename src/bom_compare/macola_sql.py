"""Live Macola access: model search and BOM explosion. READ-ONLY.

- Runs only the two SELECT queries in `sql/` (macola_model_search.sql,
  macola_bom_explosion.sql). Every query text passes `assert_read_only()`
  before it is sent: one statement, starting with SELECT or WITH, no
  INSERT / UPDATE / DELETE / MERGE / EXEC / DDL keywords.
- The connection is opened with Windows authentication, `ApplicationIntent=ReadOnly`
  and pyodbc's `readonly=True` (SQL_MODE_READ_ONLY), autocommit off, and is
  rolled back and closed after each call; nothing is ever committed.
- Settings: built-in defaults (server BITZERSQL, database 010, Windows
  authentication, read-only). An optional `config.local.ini` next to
  BOMCompare.exe or in the repository folder overrides them (jacob's decision
  2026-12-03: server and database may be in the repo; no credentials exist).
- ODBC driver: no setting needed. The newest installed SQL Server driver is
  picked from `pyodbc.drivers()` (ODBC Driver 18, 17, 13 for SQL Server, then
  the "SQL Server" driver that ships with Windows).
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

# Built-in defaults: a coworker needs no settings file.
DEFAULT_SERVER = "BITZERSQL"
DEFAULT_DATABASE = "010"
DEFAULT_TIMEOUT = "15"
SOURCE_BUILT_IN = "built-in"
SOURCE_CONFIG = "config.local.ini"
# Newest first. Any other "ODBC Driver N for SQL Server" is ranked by N.
DRIVER_PREFERENCE = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "ODBC Driver 13 for SQL Server",
    "SQL Server",
)
PLACEHOLDER_VALUES = {"", "YOUR_SQL_SERVER", "YOUR_DATABASE"}

_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|EXEC|EXECUTE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|DENY|"
    r"BACKUP|RESTORE|DBCC|SHUTDOWN|INTO|OPENROWSET|OPENQUERY|SP_\w+|XP_\w+)\b",
    re.IGNORECASE,
)


class MacolaConfigError(RuntimeError):
    """A setting problem with a plain message for the user (bad config.local.ini, no driver)."""


class NoDriverError(MacolaConfigError):
    """No SQL Server ODBC driver is installed on this PC."""


class MacolaUnavailableError(MacolaConfigError):
    """Macola could not be opened (network, permission); the message is the plain reason."""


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

def _config_places() -> list[Path]:
    """Where config.local.ini may live: next to BOMCompare.exe, or the repository folder."""
    places = []
    if getattr(sys, "frozen", False):
        places.append(Path(sys.executable).parent)
    places.append(Path(__file__).resolve().parents[2])
    return places


def find_config(path: str | Path | None = None) -> Path | None:
    """The optional override file, or None (then the built-in defaults are used)."""
    if path:
        return Path(path)
    for p in _config_places():
        if (p / CONFIG_NAME).is_file():
            return p / CONFIG_NAME
    return None


def built_in_config() -> dict:
    return {"server": DEFAULT_SERVER, "database": DEFAULT_DATABASE, "timeout": DEFAULT_TIMEOUT,
            "source": SOURCE_BUILT_IN, "config_path": ""}


def read_config(path: str | Path | None = None) -> dict:
    """Settings: config.local.ini (optional override) -> built-in defaults.

    Keys: server, database, timeout, optional driver and sql_dir, plus
    `source` ("built-in" or "config.local.ini") and `config_path`.
    A missing file, a missing [macola] section or placeholder values all fall
    back to the built-in value for that key; nothing is required.
    """
    cfg = built_in_config()
    found = find_config(path)
    if found is None or not found.is_file():
        return cfg
    parser = configparser.ConfigParser()
    try:
        parser.read(found, encoding="utf-8")
    except configparser.Error as exc:
        raise MacolaConfigError(f"{found} could not be read ({exc}). Fix it or delete it to use the "
                                "built-in settings.") from None
    if "macola" not in parser:
        return cfg
    overrides = {k: v.strip() for k, v in parser["macola"].items()
                 if v.strip() and v.strip() not in PLACEHOLDER_VALUES}
    if overrides:
        cfg.update(overrides)
        cfg["source"] = SOURCE_CONFIG
        cfg["config_path"] = str(found)
    return cfg


def _driver_rank(name: str) -> tuple:
    m = re.fullmatch(r"ODBC Driver (\d+(?:\.\d+)?) for SQL Server", name.strip(), re.IGNORECASE)
    if m:
        return (2, float(m.group(1)))
    if name.strip().lower() == "sql server":
        return (1, 0.0)
    return (0, 0.0)


def installed_drivers() -> list[str]:
    import pyodbc  # imported here so the rest of the tool works without it

    return list(pyodbc.drivers())


def pick_driver(available: list[str] | None = None, wanted: str | None = None) -> str:
    """Newest SQL Server driver installed: ODBC Driver 18 / 17 / 13 for SQL Server, then "SQL Server".

    `wanted` (driver from config.local.ini) is used when it is installed.
    Raises NoDriverError when none is installed.
    """
    available = installed_drivers() if available is None else list(available)
    if wanted and wanted in available:
        return wanted
    usable = [d for d in available if _driver_rank(d)[0] > 0]
    if not usable:
        raise NoDriverError("No SQL Server driver found on this PC. Ask IT to install "
                            "\"ODBC Driver 18 for SQL Server\" from Microsoft.")
    return max(usable, key=_driver_rank)


def connection_string(cfg: dict) -> str:
    """Windows authentication, read-only intent. No user name or password is ever used."""
    driver = cfg.get("driver") or DRIVER_PREFERENCE[1]
    text = (
        f"DRIVER={{{driver}}};"
        f"SERVER={cfg.get('server') or DEFAULT_SERVER};DATABASE={cfg.get('database') or DEFAULT_DATABASE};"
        "Trusted_Connection=yes;ApplicationIntent=ReadOnly;"
    )
    if _driver_rank(driver) >= (2, 18.0):
        # Driver 18 encrypts by default and checks the certificate; our internal
        # server has no public certificate, so trust the server's own one.
        text += "Encrypt=yes;TrustServerCertificate=yes;"
    return text


def resolve(cfg: dict | None = None, available: list[str] | None = None) -> dict:
    """Settings with the ODBC driver chosen (key `driver`)."""
    cfg = dict(cfg or read_config())
    cfg["driver"] = pick_driver(available, cfg.get("driver"))
    return cfg


def connect(cfg: dict | None = None):
    """Open a read-only pyodbc connection (built-in settings, or config.local.ini overrides)."""
    import pyodbc  # imported here so the rest of the tool works without it

    given = cfg
    cfg = resolve(cfg)
    if isinstance(given, dict):
        given["driver"] = cfg["driver"]  # so the caller can show it on Run info
    timeout = int(cfg.get("timeout", DEFAULT_TIMEOUT) or DEFAULT_TIMEOUT)
    return pyodbc.connect(connection_string(cfg), autocommit=False, readonly=True, timeout=timeout)


def settings_lines(cfg: dict) -> list[tuple[str, str]]:
    """Run info rows: where the settings came from and which driver was used."""
    source = cfg.get("source", SOURCE_BUILT_IN)
    if source == SOURCE_CONFIG and cfg.get("config_path"):
        source = f"{SOURCE_CONFIG} ({cfg['config_path']})"
    return [
        ("Macola settings", source),
        ("Macola server", cfg.get("server", "")),
        ("Macola database", cfg.get("database", "")),
        ("ODBC driver", cfg.get("driver", "") or "(not chosen)"),
        ("Macola access", "Windows authentication, read-only (ApplicationIntent=ReadOnly, SELECT only)"),
    ]


# Error texts from SQL Server / ODBC, matched to a plain message for coworkers.
_UNREACHABLE = ("08001", "HYT00", "08S01", "Login timeout expired", "TCP Provider", "Named Pipes Provider",
                "server was not found", "network-related", "SQL Server Network Interfaces",
                "does not exist or access denied", "Server is not found")
_NO_ACCESS = ("28000", "18456", "4060", "Login failed", "Cannot open database", "permission was denied",
              "not able to access the database", "SELECT permission")


def plain_reason(exc: BaseException, cfg: dict | None = None) -> str:
    """One plain sentence a coworker can act on."""
    cfg = cfg or {}
    server = cfg.get("server") or DEFAULT_SERVER
    database = cfg.get("database") or DEFAULT_DATABASE
    if isinstance(exc, NoDriverError):
        return str(exc)
    text = str(exc)
    if "IM002" in text or "Data source name not found" in text:
        return (f"No SQL Server driver found on this PC (driver '{cfg.get('driver', '')}' could not be loaded). "
                "Ask IT to install \"ODBC Driver 18 for SQL Server\" from Microsoft.")
    low = text.lower()
    if any(k.lower() in low for k in _NO_ACCESS) and not any(k.lower() in low for k in ("08001", "hyt00")):
        return (f"Your Windows login has no read access to Macola database {database}. "
                f"Ask IT to give your Windows login read access to Macola database {database}.")
    if any(k.lower() in low for k in _UNREACHABLE):
        return (f"Can't reach the Macola server {server}. Are you on the BITZER network or VPN? "
                "Connect, then click this bar to check again.")
    return text.strip().splitlines()[0] if text.strip() else type(exc).__name__


def _run(sql: str, params: list, connection=None, cfg: dict | None = None) -> pd.DataFrame:
    assert_read_only(sql)
    own = connection is None
    if own:
        if cfg is None:
            cfg = read_config()
        try:
            conn = connect(cfg)
        except (ImportError, MacolaConfigError):
            raise
        except Exception as exc:  # noqa: BLE001 - pyodbc errors: turn into a plain sentence
            raise MacolaUnavailableError(plain_reason(exc, cfg)) from exc
    else:
        conn = connection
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
    # Every parameter is plain text: the legacy "SQL Server" ODBC driver can't bind a
    # date (HYC00 "Optional feature not implemented"). 'YYYYMMDD' casts safely in SQL.
    frame = _run(sql_text(EXPLOSION_SQL, cfg_dir), [model, as_of.strftime("%Y%m%d")], connection, cfg)
    bom = load_macola_frame(frame, model=model, as_of=as_of)
    if frame.empty:
        bom.warnings.append(f"Macola returned no BOM lines for model {model}.")
    return bom
