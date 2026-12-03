"""Entry point for the form and the packaged exe."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _print(text: str) -> None:
    try:
        print(text)
    except Exception:  # noqa: BLE001 - e.g. a console that can't show a character
        pass


def main(argv=None) -> int:
    import os

    for name in ("stdout", "stderr"):  # windowed exe: keep argparse/print from crashing
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    p = argparse.ArgumentParser(prog="BOMCompare", description="BOM Comparison Tool (Macola vs SAP).")
    p.add_argument("--self-test", action="store_true", help="Run a synthetic comparison without a window and exit.")
    p.add_argument("--out", type=Path, help="Folder for the self-test report and log.")
    args = p.parse_args(argv)

    from bom_compare import __version__

    from .appfiles import log, log_startup, setup_logging

    setup_logging()
    log_startup(__version__)

    if args.self_test:
        from .selftest import run_self_test

        ok, lines = run_self_test(args.out)
        _print("\n".join(lines))
        log.info("Self-test %s", "PASSED" if ok else "FAILED")
        return 0 if ok else 1

    from .form import launch

    launch()
    return 0


if __name__ == "__main__":
    sys.exit(main())
