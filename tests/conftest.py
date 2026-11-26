import shutil

import pytest

from multisim_spice_mcp import ngspice
from multisim_spice_mcp.ngspice import find_ngspice

HAS_NGSPICE = find_ngspice() is not None


def pytest_collection_modifyitems(config, items):
    if HAS_NGSPICE:
        return
    skip = pytest.mark.skip(reason="ngspice is not installed")
    for item in items:
        if "ngspice" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def no_ngspice(monkeypatch):
    monkeypatch.setenv("NGSPICE_PATH", "")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(ngspice, "_WINDOWS_GUESSES", [])
