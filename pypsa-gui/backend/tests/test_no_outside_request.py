# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Opening a project asks nobody outside.

PyPSA asks GitHub for its newest version inside a process's first read of a
network, with no time limit, while the app holds the one netCDF lock.
"""

import multiprocessing
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import pypsa
import pytest
from pypsa.common import _check_for_update

from services.pypsa_service import PyPSAService

BACKEND = Path(__file__).resolve().parents[1]
VARIABLE = "PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS"
SAY = "print(pypsa.options.general.allow_network_requests)"


@pytest.fixture
def asked(monkeypatch):
    """Every address a request was made to."""
    out = []
    _check_for_update.cache_clear()  # PyPSA asks once and keeps the answer

    def urlopen(request, *_args, **_kwargs):
        out.append(getattr(request, "full_url", request))
        raise OSError("no request in this test")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    yield out
    _check_for_update.cache_clear()


@pytest.fixture
def network():
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=10, marginal_cost=1)
    n.add("Load", "l", bus="b", p_set=5)
    return n


def test_save_open_and_solve_make_no_request(asked, network, tmp_path):
    from gridspine.producers.pypsa_nodal import load_solved_network

    path = tmp_path / "network.nc"
    with PyPSAService.get_netcdf_io_lock():
        PyPSAService.export_network_to_netcdf(network, path)
        n = pypsa.Network()
        PyPSAService.import_network_from_netcdf(n, path)
    n.optimize(solver_name="highs")
    load_solved_network(path)
    assert asked == []


def _in_a_new_process(code, **env):
    keep = {k: v for k, v in os.environ.items() if k != VARIABLE}
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**keep, **env, "PYTHONPATH": f"{BACKEND}{os.pathsep}{BACKEND.parents[1]}"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()[-1]


@pytest.mark.parametrize(
    "imports",
    [
        "import services, pypsa",
        "import pypsa, services",
        "import pypsa, gridspine.producers.pypsa_nodal",
        "import gridspine.ingest.excel_import, pypsa",
        "import pypsa, gridspine.ingest.excel_import",
    ],
)
def test_it_is_off_in_every_process_whatever_is_imported_first(imports):
    assert _in_a_new_process(f"{imports}\n{SAY}") == "False"


@pytest.mark.parametrize(
    "imports",
    [
        "import services, pypsa",
        "import pypsa, services",
        "import gridspine, pypsa",
        "import pypsa, gridspine",
    ],
)
def test_an_operator_can_still_allow_it(imports):
    assert _in_a_new_process(f"{imports}\n{SAY}", **{VARIABLE: "true"}) == "True"


def _option(conn):
    conn.send(pypsa.options.general.allow_network_requests)


def test_a_spawned_child_has_it_off_too():
    ctx = multiprocessing.get_context("spawn")
    ours, theirs = ctx.Pipe()
    child = ctx.Process(target=_option, args=(theirs,))
    child.start()
    assert ours.poll(60) and ours.recv() is False
    child.join(10)
