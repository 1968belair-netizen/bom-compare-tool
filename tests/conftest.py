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
