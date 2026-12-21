"""Form logic without widgets, so it can be tested anywhere.

`build_options` checks what the user entered and makes a RunOptions.
`Worker` runs a job on a background thread and hands results back through a
queue that the form polls, so the window never freezes and errors never crash it.
"""

from __future__ import annotations

import datetime as _dt
import os
import queue
import re
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path

from . import backend

SOURCE_LIVE = "live"
SOURCE_FILE = "file"


@dataclass
class FormValues:
    source: str = SOURCE_FILE          # "live" or "file"
    live_model: str = ""               # picked from the search list
    macola_file: str = ""
    sap_file: str = ""
    as_of: str = ""                    # YYYY-MM-DD; blank = today
    previous_report: str = ""
    order_qty: str = ""                # blank = from the SAP file (RawHeader), else 1
    out_folder: str = ""
    configurable_material: str = ""    # SAP configurable material (super BOM), optional
    configured_material: str = ""      # SAP configured material (variant), optional
    output: str = "side"               # "side" (Side by side, default); advanced: "corrections" or "both"


class InputError(ValueError):
    """Something the user entered needs fixing. The message is shown as is."""


def default_out_folder() -> Path:
    return Path.home() / "Documents" / "BOM Comparison Output"


def parse_date(text: str) -> _dt.date:
    text = (text or "").strip()
    if not text:
        return _dt.date.today()
    try:
        return _dt.datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise InputError(f"As-of date '{text}' is not a date. Use YYYY-MM-DD, for example 2026-12-03.") from None


def _existing_file(text: str, label: str, suffixes: tuple) -> Path:
    if not text.strip():
        raise InputError(f"Choose the {label}.")
    p = Path(text.strip())
    if not p.is_file():
        raise InputError(f"The {label} was not found: {p}")
    if p.suffix.lower() not in suffixes:
        raise InputError(f"The {label} must be {' or '.join(suffixes)}: {p.name}")
    return p


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "model"


def is_batch(v: FormValues) -> bool:
    """The SAP box holds a folder: bulk mode (live Macola, one comparison per export)."""
    text = (v.sap_file or "").strip()
    return bool(text) and Path(text).is_dir()


def build_batch_options(v: FormValues):
    from bom_compare.batch import BatchOptions
    folder = Path(v.sap_file.strip())
    if not folder.is_dir():
        raise InputError(f"The folder of SAP exports was not found: {folder}")
    out = Path(v.out_folder.strip()) if v.out_folder.strip() else default_out_folder()
    as_of = parse_date(v.as_of) if v.as_of.strip() else None
    return BatchOptions(folder=folder, out=out, as_of=as_of)


def build_options(v: FormValues, now: _dt.datetime | None = None):
    """Check the form and return a backend.RunOptions. Raises InputError with a plain message."""
    sap = _existing_file(v.sap_file, "SAP export file", (".xlsx", ".xlsm"))
    macola_file, live_model = None, None
    if v.source == SOURCE_LIVE:
        live_model = v.live_model.strip()
        if not live_model:
            raise InputError("Search for a Macola model and pick one from the list.")
        label = live_model
    elif v.source == SOURCE_FILE:
        macola_file = _existing_file(v.macola_file, "Macola file", (".csv", ".xlsx", ".xlsm"))
        label = macola_file.stem
    else:
        raise InputError("Choose a Macola source.")
    as_of = parse_date(v.as_of)
    previous = None
    if v.previous_report.strip():
        previous = _existing_file(v.previous_report, "previous report", (".xlsx", ".xlsm"))
    order_qty = _order_qty(v.order_qty)
    folder = Path(v.out_folder.strip()) if v.out_folder.strip() else default_out_folder()
    stamp = (now or _dt.datetime.now()).strftime("%Y%m%d_%H%M%S")
    out = folder / f"BOM_compare_{safe_name(label)}_{stamp}.xlsx"
    extra = {}
    fields = getattr(backend.RunOptions, "__dataclass_fields__", {})
    output = (getattr(v, "output", "") or "side").strip()
    if output not in ("side", "corrections", "both"):
        raise InputError("Choose 'Side by side' or 'Advanced: full report'.")
    if "output" in fields:
        extra["output"] = output
    for name in ("configurable_material", "configured_material"):
        value = re.sub(r"\s+", "", getattr(v, name, "") or "")
        if value and not value.isalnum():
            raise InputError(f"The SAP {name.split('_')[0]} material '{value}' should be a material number.")
        if name in fields:
            extra[name] = value
    return backend.RunOptions(
        sap_file=sap, macola_file=macola_file, live_model=live_model, as_of=as_of,
        previous_report=previous, order_qty=order_qty, out=out, **extra,
    )


def _blank_order_qty():
    """What the pipeline wants for "not typed": None once it reads RawHeader (PR #14), else 1."""
    f = getattr(backend.RunOptions, "__dataclass_fields__", {}).get("order_qty")
    return None if f is not None and f.default is None else 1.0


def _order_qty(text: str):
    text = (text or "").strip()
    if not text:
        return _blank_order_qty()
    try:
        qty = float(text.replace(",", "."))
    except ValueError:
        raise InputError(f"Order quantity '{text}' is not a number.") from None
    if qty <= 0:
        raise InputError("Order quantity must be more than 0.")
    return qty


def friendly_error(exc: BaseException) -> str:
    """One plain line for the form; the full traceback goes to the details box."""
    if isinstance(exc, (InputError, backend.PipelineError)) or \
            any(c.__name__ == "MacolaConfigError" for c in type(exc).__mro__):
        return str(exc)
    if isinstance(exc, PermissionError):
        return f"Windows refused access to a file. Is it open in Excel? ({exc})"
    name = type(exc).__name__
    if name == "NoSilentDropsError":
        return f"Stopped: a line would have been dropped from the report. {exc}"
    return f"{name}: {exc}"


@dataclass
class Message:
    kind: str          # "done" | "error" | "progress"
    payload: object    # result, or (short text, traceback text)


class Worker:
    """Runs one job at a time on a daemon thread; results land in `self.messages`."""

    def __init__(self):
        self.messages: "queue.Queue[Message]" = queue.Queue()
        self._thread: threading.Thread | None = None

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, func, *args) -> None:
        if self.busy:
            raise RuntimeError("A job is already running.")

        def target():
            try:
                self.messages.put(Message("done", func(*args)))
            except BaseException as exc:  # noqa: BLE001 - every error goes to the form
                self.messages.put(Message("error", (friendly_error(exc), traceback.format_exc())))

        self._thread = threading.Thread(target=target, daemon=True)
        self._thread.start()

    def progress(self, text: str) -> None:
        """Safe to call from the worker thread: the form shows it on its next poll."""
        self.messages.put(Message("progress", str(text)))

    def join(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)


def attach_progress(opts, callback) -> None:
    """Give the pipeline a progress callback when it supports one (Package C's RunOptions.progress)."""
    if "progress" in getattr(type(opts), "__dataclass_fields__", {}):
        opts.progress = callback


def open_folder(path: Path) -> None:
    """Open a folder in Explorer. Windows only (os.startfile); no subprocess."""
    path = Path(path)
    if not hasattr(os, "startfile"):
        raise backend.NotAvailableError(f"Opening folders works on Windows only. Folder: {path}")
    os.startfile(str(path))  # noqa: S606 - Windows shell open, not a process we manage
