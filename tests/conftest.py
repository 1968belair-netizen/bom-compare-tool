import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import synthetic_boms as syn  # noqa: E402
from bom_compare.macola_loader import load_macola_frame  # noqa: E402
from bom_compare.report import run_comparison  # noqa: E402
from bom_compare.sap_loader import load_sap_rawdata  # noqa: E402


@pytest.fixture
def sap():
    return load_sap_rawdata(syn.sap_rawdata(), source_name=syn.SAP_FILE_NAME)


@pytest.fixture
def macola():
    return load_macola_frame(syn.macola_query_result(), model=syn.MACOLA_MODEL)


@pytest.fixture
def run(macola, sap):
    return run_comparison(macola, sap)


@pytest.fixture(autouse=True)
def _no_local_model_list(monkeypatch):
    """Tests never read a real model list from the local folder (or config.local.ini) on the laptop."""
    from bom_compare import model_list
    monkeypatch.setattr(model_list, "_places", lambda: [])


@pytest.fixture(autouse=True)
def _logs_in_tmp(tmp_path_factory, monkeypatch):
    """The form and app write bomcompare_log.txt / bomcompare_crash.txt; keep them out of local\\."""
    logdir = tmp_path_factory.mktemp("bomcompare_logs")
    monkeypatch.setenv("BOMCOMPARE_LOG_DIR", str(logdir))
    yield logdir
    from bom_compare.ui.appfiles import log

    for h in list(log.handlers):  # release the file so tmp cleanup works on Windows
        log.removeHandler(h)
        h.close()
