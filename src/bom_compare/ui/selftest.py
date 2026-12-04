"""Headless self-test: run one synthetic comparison through the same path the form uses.

Used by the build smoke test (`BOMCompare.exe --self-test --out <folder>`) and
handy on the laptop to check a fresh install. Synthetic data only.
Exit code 0 = passed. A log file `self_test.log` is written next to the report,
because the packaged exe has no console.
"""

from __future__ import annotations

import datetime as _dt
import sys
import tempfile
import traceback
from pathlib import Path

from . import backend, controller

EXPECTED_SHEETS = {"Summary", "Side by side", "Run info"}


def _synthetic_module():
    try:
        import synthetic_boms  # bundled into the packaged app by packaging/build.py
        return synthetic_boms
    except ImportError:
        pass
    here = Path(__file__).resolve()
    for parent in here.parents:
        fixtures = parent / "tests" / "fixtures"
        if (fixtures / "synthetic_boms.py").is_file():
            sys.path.insert(0, str(fixtures))
            import synthetic_boms
            return synthetic_boms
    raise RuntimeError("Synthetic fixtures (synthetic_boms) are not bundled with this build.")


def run_self_test(out_folder: Path | None = None) -> tuple[bool, list[str]]:
    log: list[str] = [f"Self-test at {_dt.datetime.now():%Y-%m-%d %H:%M:%S}",
                      "Pipeline: pipeline.run",
                      f"Live Macola search in build: {'yes' if backend.LIVE_MACOLA_AVAILABLE else 'no'}"]
    out_folder = Path(out_folder) if out_folder else Path(tempfile.mkdtemp(prefix="bom_selftest_"))
    ok = False
    try:
        syn = _synthetic_module()
        inputs = out_folder / "inputs"
        inputs.mkdir(parents=True, exist_ok=True)
        sap_path = inputs / syn.SAP_FILE_NAME
        syn.sap_rawdata().to_excel(sap_path, sheet_name="RawData", index=False)
        macola_path = inputs / f"{syn.MACOLA_MODEL}.csv"
        syn.macola_query_result().to_csv(macola_path, index=False)

        values = controller.FormValues(
            source=controller.SOURCE_FILE, macola_file=str(macola_path), sap_file=str(sap_path),
            as_of="", out_folder=str(out_folder), output="both",  # both workbooks, so both are checked
        )
        opts = controller.build_options(values)
        worker = controller.Worker()  # same thread path as the form
        controller.attach_progress(opts, worker.progress)
        worker.start(backend.run, opts)
        worker.join(timeout=600)
        msg = worker.messages.get_nowait()
        while msg.kind == "progress":
            log.append(f"  {msg.payload}")
            msg = worker.messages.get_nowait()
        if msg.kind != "done":
            short, tb = msg.payload
            log += [f"FAILED: {short}", tb]
        else:
            report = Path(msg.payload)
            from openpyxl import load_workbook

            sheets = set(load_workbook(report, read_only=True).sheetnames)
            missing = EXPECTED_SHEETS - sheets
            log.append(f"Report: {report}")
            log.append(f"Sheets: {', '.join(sorted(sheets))}")
            corr = sorted(report.parent.glob("*_CORRECTIONS_*.xlsx"))
            log.append(f"Corrections: {corr[-1] if corr else 'not written'}")
            if missing:
                log.append(f"FAILED: missing sheets {sorted(missing)}")
            elif not corr:
                log.append("FAILED: no Corrections workbook written")
            else:
                ok = True
                log.append("PASSED")
    except BaseException:  # noqa: BLE001
        log += ["FAILED", traceback.format_exc()]
    try:
        out_folder.mkdir(parents=True, exist_ok=True)
        (out_folder / "self_test.log").write_text("\n".join(log) + "\n", encoding="utf-8")
    except OSError:
        pass
    return ok, log
