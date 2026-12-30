import importlib.util
from pathlib import Path

import pytest

from gridspine.static.parallel import WORKERS_ENV

_SHARD = Path(__file__).parents[2] / "pypsa-gui" / "backend" / "tests" / "_shard.py"


def pytest_addoption(parser, pluginmanager):
    """
    The GUI backend's shard options (``--num-shards``, ...) for this suite too.

    The one file is loaded by path, so nothing joins ``sys.path``: its folder has
    a ``conftest.py`` and a ``fixtures`` package of its own.
    """
    if pluginmanager.has_plugin("tests._shard"):  # a run that has the backend's too
        return
    spec = importlib.util.spec_from_file_location("gridspine_shard", _SHARD)
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    pluginmanager.register(plugin, spec.name)


@pytest.fixture(autouse=True)
def _serial_island_checks(monkeypatch):
    """The island checks run in this process (``parallel.ordered_map`` at
    one worker), so a test's monkeypatch reaches them; a test of the worker
    processes sets its own count."""
    monkeypatch.setenv(WORKERS_ENV, "1")
