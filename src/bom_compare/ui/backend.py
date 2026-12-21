"""What the form calls: Package C's pipeline (run, search_models) on top of Package A's macola_sql."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from bom_compare import pipeline
from bom_compare.pipeline import PipelineError, RunOptions

# Kept for the self-test log and for older callers; the stub is gone now that pipeline.py is on main.
PIPELINE_IS_STUB = False
LIVE_MACOLA_AVAILABLE = importlib.util.find_spec("bom_compare.macola_sql") is not None

__all__ = ["RunOptions", "PipelineError", "NotAvailableError", "run", "search_models",
           "LIVE_MACOLA_AVAILABLE", "PIPELINE_IS_STUB"]


class NotAvailableError(PipelineError):
    """A feature this build does not have."""


def run(opts: RunOptions) -> Path:
    return Path(pipeline.run(opts))


def run_batch(opts):
    from bom_compare import batch
    return batch.run_batch(opts)


def search_models(prefix: str) -> list[tuple[str, str]]:
    return [(str(n), str(d)) for n, d in pipeline.search_models(prefix)]
