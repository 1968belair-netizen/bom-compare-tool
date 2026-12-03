"""Log and crash files next to BOMCompare.exe (the RMA Tools pattern).

Packaged app: bomcompare_log.txt and bomcompare_crash.txt sit in the same folder
as BOMCompare.exe. Running from source: they go in local\\ (gitignored).
The README tells users to send the last lines of the log to Jacob.
"""

from __future__ import annotations

import datetime as _dt
import getpass
import logging
import os
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_NAME = "bomcompare_log.txt"
CRASH_NAME = "bomcompare_crash.txt"
LOGGER_NAME = "bomcompare"

log = logging.getLogger(LOGGER_NAME)


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


LOG_DIR_ENV = "BOMCOMPARE_LOG_DIR"


def app_dir() -> Path:
    """Folder for the log and crash files: BOMCOMPARE_LOG_DIR if set (tests use tmp_path),
    else the folder that holds BOMCompare.exe (packaged), else the repository's local\\ folder (source)."""
    override = os.environ.get(LOG_DIR_ENV, "").strip()
    if override:
        return Path(override)
    if is_frozen():
        return Path(sys.executable).resolve().parent
    root = Path(__file__).resolve().parents[3]
    return root / "local"


def windows_user() -> str:
    domain = os.environ.get("USERDOMAIN", "")
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = os.environ.get("USERNAME", "unknown")
    return f"{domain}\\{user}" if domain else user


def setup_logging(folder: Path | None = None) -> Path:
    """Start (or reuse) the rotating log file. Returns its path."""
    folder = Path(folder) if folder else app_dir()
    path = folder / LOG_NAME
    for h in log.handlers:
        if isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == path.resolve():
            return path
    for h in list(log.handlers):  # a different folder (tests): replace the old handler
        log.removeHandler(h)
        h.close()
    log.setLevel(logging.INFO)
    log.propagate = False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    except OSError:
        log.addHandler(logging.NullHandler())  # read-only folder: run without a log rather than fail
        return path
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(handler)
    return path


def log_startup(version: str) -> None:
    log.info("BOMCompare %s started by %s (%s, Python %s)", version, windows_user(),
             "packaged" if is_frozen() else "from source", sys.version.split()[0])


def write_crash(exc_type, exc, tb, folder: Path | None = None) -> Path:
    """Append the error to bomcompare_crash.txt and the log. Never raises."""
    folder = Path(folder) if folder else app_dir()
    path = folder / CRASH_NAME
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        log.error("Crash: %s", text.strip().splitlines()[-1] if text.strip() else exc_type)
        folder.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"===== {_dt.datetime.now():%Y-%m-%d %H:%M:%S}  user {windows_user()}\n{text}\n")
    except Exception:  # noqa: BLE001 - the crash handler must not crash
        pass
    return path


def install_crash_handlers(show=None, folder: Path | None = None) -> None:
    """Route uncaught errors (main thread and worker threads) to the crash file.

    show(message) is called after writing, e.g. a message box in the form.
    """

    def handle(exc_type, exc, tb):
        path = write_crash(exc_type, exc, tb, folder)
        if show:
            try:
                show(f"BOMCompare hit an unexpected error.\n\nDetails were saved to:\n{path}\n\n"
                     "Please send that file (or the last lines of bomcompare_log.txt) to Jacob.")
            except Exception:  # noqa: BLE001
                pass

    sys.excepthook = handle
    threading.excepthook = lambda args: handle(args.exc_type, args.exc_value, args.exc_traceback)
