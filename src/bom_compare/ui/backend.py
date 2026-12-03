"""What the form calls: the pipeline (Package C) and the Macola model search (Package A).

Both are imported if present. Until they land on main, a stub pipeline built on
the existing loaders is used, and the live model search reports that it is not
available, so the form still works with a Macola file.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

try:  # Package C: pipeline.RunOptions / pipeline.run(opts) -> Path
    from bom_compare.pipeline import RunOptions, run as _run_pipeline  # type: ignore

    PIPELINE_IS_STUB = False
except ImportError:  # pragma: no cover - depends on merge order
    PIPELINE_IS_STUB = True

    @dataclass
    class RunOptions:  # same fields as the contract in docs/status/parallel_plan.md, section 3
        sap_file: Path
        macola_file: Path | None = None
        live_model: str | None = None
        as_of: _dt.date | None = None
        previous_report: Path | None = None
        order_qty: float = 1.0
        tolerance: float = 0.02
        out: Path = field(default_factory=lambda: Path("output") / "bom_compare.xlsx")

    def _run_pipeline(opts: "RunOptions") -> Path:
        return _stub_run(opts)

try:  # Package A: macola_sql.search_models(prefix) -> [(number, description)]
    from bom_compare.macola_sql import search_models as _search_models  # type: ignore

    LIVE_MACOLA_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on merge order
    _search_models = None
    LIVE_MACOLA_AVAILABLE = False


class NotAvailableError(RuntimeError):
    """A feature this build does not have yet."""


def run(opts: "RunOptions") -> Path:
    return Path(_run_pipeline(opts))


def search_models(prefix: str) -> list[tuple[str, str]]:
    if _search_models is None:
        raise NotAvailableError(
            "Live Macola search is not in this build yet. Choose 'Macola file' and pick a saved query result."
        )
    return [(str(n), str(d)) for n, d in _search_models(prefix)]


# ---------------------------------------------------------------- stub pipeline

def _read_table(path: Path):
    import pandas as pd

    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    return pd.read_excel(path, dtype=str)


def _stub_run(opts) -> Path:
    """Stand-in for pipeline.run until Package C merges. Uses only what is on main."""
    import pandas as pd

    from bom_compare.macola_loader import load_macola_frame
    from bom_compare.report import run_comparison, write_workbook
    from bom_compare.sap_loader import load_sap_file
    from bom_compare.units import UnitMap

    unit_map = UnitMap(tolerance=opts.tolerance)
    if opts.previous_report:
        frame = pd.read_excel(opts.previous_report, sheet_name="Unit map", dtype=str)
        unit_map = UnitMap.from_frame(frame, tolerance=opts.tolerance)
    if opts.live_model:
        try:
            from bom_compare.macola_sql import load_model
        except ImportError:
            raise NotAvailableError("Live Macola loading is not in this build yet. Use a Macola file.") from None
        macola = load_model(opts.live_model, as_of=opts.as_of)
    elif opts.macola_file:
        macola = load_macola_frame(_read_table(Path(opts.macola_file)), model=Path(opts.macola_file).stem,
                                   as_of=opts.as_of)
    else:
        raise ValueError("No Macola source chosen.")
    sap = load_sap_file(opts.sap_file, order_qty=opts.order_qty)
    result = run_comparison(macola, sap, unit_map)
    result.run_info.append(("Run by", "Windows form (stub pipeline until Package C merges)"))
    return write_workbook(result, opts.out)
