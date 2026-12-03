"""Startup check for the banner at the top of the form (the RMA Tools pattern).

Green: Macola connected, shows the Windows user SQL Server sees.
Red: the plain reason (no config.local.ini, placeholder values, driver missing,
server unreachable, no permission). Read-only: one SELECT of the login name.
"""

from __future__ import annotations

from dataclasses import dataclass

from .appfiles import log, windows_user


@dataclass
class Banner:
    ok: bool
    text: str


def _short(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text if len(text) <= 220 else text[:217] + "..."


def check_macola() -> Banner:
    try:
        from bom_compare import macola_sql
    except ImportError:
        return Banner(False, "Macola: live access is not in this build. Use a saved Macola file.")
    try:
        cfg = macola_sql.read_config()
    except Exception as exc:  # noqa: BLE001 - MacolaConfigError and friends
        return Banner(False, f"Macola not connected: {_short(exc)}")
    where = f"{cfg.get('database', '')}"
    try:
        conn = macola_sql.connect(cfg)
    except ImportError:
        return Banner(False, "Macola not connected: pyodbc is missing from this build.")
    except Exception as exc:  # noqa: BLE001
        reason = _short(exc)
        if "IM002" in reason or "Data source name not found" in reason:
            reason = f"ODBC driver '{cfg.get('driver', '')}' is not installed on this PC. Ask IT. ({reason})"
        return Banner(False, f"Macola not connected (database {where}): {reason}")
    try:
        cur = conn.cursor()
        cur.execute("SELECT SUSER_SNAME()")
        row = cur.fetchone()
        login = (row[0] if row and row[0] else None) or windows_user()
    except Exception as exc:  # noqa: BLE001
        return Banner(False, f"Macola connected but a read-only test query failed: {_short(exc)}")
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    import os

    pc = os.environ.get("COMPUTERNAME", "")
    on_pc = f" on {pc}" if pc else ""
    return Banner(True, f"Database: {where}     Connected as: {login}{on_pc}     Access: read-only")


def check_and_log() -> Banner:
    b = check_macola()
    (log.info if b.ok else log.warning)("Startup banner: %s", b.text)
    return b
