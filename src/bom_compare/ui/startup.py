"""Startup check for the banner at the top of the form (the RMA Tools pattern).

Green: Macola connected, shows the Windows user SQL Server sees.
Red: one plain sentence a coworker can act on: can't reach the server (not on
the BITZER network/VPN), no read access to the database, no SQL Server driver.
Both show where the settings came from ("built-in" or "config.local.ini").
Read-only: one SELECT of the login name.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .appfiles import log, windows_user


@dataclass
class Banner:
    ok: bool
    text: str


def _short(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return text if len(text) <= 220 else text[:217] + "..."


def _settings_note(cfg: dict) -> str:
    return f"Settings: {cfg.get('source') or 'built-in'}"


def check_macola() -> Banner:
    try:
        from bom_compare import macola_sql
    except ImportError:
        return Banner(False, "Macola: live access is not in this build. Use a saved Macola file.")
    try:
        cfg = macola_sql.read_config()
    except Exception as exc:  # noqa: BLE001 - unreadable config.local.ini
        return Banner(False, f"Macola not connected: {_short(exc)}     Settings: config.local.ini")
    note = _settings_note(cfg)
    try:
        conn = macola_sql.connect(cfg)
    except ImportError:
        return Banner(False, f"Macola not connected: pyodbc is missing from this build.     {note}")
    except Exception as exc:  # noqa: BLE001
        reason = macola_sql.plain_reason(exc, cfg) if hasattr(macola_sql, "plain_reason") else _short(exc)
        return Banner(False, f"Macola not connected: {reason}     {note}")
    try:
        cur = conn.cursor()
        cur.execute("SELECT SUSER_SNAME()")
        row = cur.fetchone()
        login = (row[0] if row and row[0] else None) or windows_user()
    except Exception as exc:  # noqa: BLE001
        reason = macola_sql.plain_reason(exc, cfg) if hasattr(macola_sql, "plain_reason") else _short(exc)
        return Banner(False, f"Macola connected but a read-only test query failed: {reason}     {note}")
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    pc = os.environ.get("COMPUTERNAME", "")
    on_pc = f" on {pc}" if pc else ""
    where = f"{cfg.get('server', '')} / {cfg.get('database', '')}"
    return Banner(True, f"Macola: {where}     Connected as: {login}{on_pc}     Access: read-only     {note}")


def check_and_log() -> Banner:
    b = check_macola()
    (log.info if b.ok else log.warning)("Startup banner: %s", b.text)
    return b
