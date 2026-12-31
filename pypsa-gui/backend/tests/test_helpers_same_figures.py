# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Helper budgets change parallelism without changing the engineering results."""

import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from services.adequacy.product_reliability import product_reliability
from services.adequacy.product_system import read_system
from services.adequacy.product_workers import Crew
from services.helper_share import given, split
from services.solver import process_uc
from tests.test_product_system import _hub
from tests.test_product_workers import few_worst_years  # noqa: F401


def _meet(_dispatch, directory):
    # Hold each worker until all eight have actually started.
    pid = os.getpid()
    (directory / str(pid)).touch()
    deadline = time.monotonic() + 180
    while len(list(directory.iterdir())) < 8:
        if time.monotonic() > deadline:
            raise TimeoutError("the four crews never met")
        time.sleep(0.1)
    return pid


def test_four_crews_share_eight_processes(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 9)
    system = read_system(_hub())

    def work(count):
        with given(count), Crew() as crew:
            assert crew.workers == 2
            return crew.on(system)(_meet, [tmp_path] * 2)

    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(work, split(9, 4, 8)))
    assert len({pid for group in groups for pid in group}) == 8


def test_product_figures_match(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    network = _hub(
        300.0, outage_rate_value=0.02, outage_rate_basis="FOR", mttr_hours=30.0
    )
    results = []
    for count in (1, 2):
        with given(count):
            results.append(product_reliability(network, looks=(25,), seed=8))
    assert results[0]["periods"]["ALL"]["products"]["h2"]["in_time"]["share"] < 1.0
    assert results[0] == results[1]


def test_ammonia_binary_checks_match(monkeypatch):
    from project_templates import eh_templates
    from routers.projects import _solver_config_from_dict
    from services.solver_service import run_simulation

    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    template = "eh_ammonia_staged"
    network = eh_templates.BUILDERS[template]()
    config = _solver_config_from_dict(eh_templates.solver_config(template))
    status, condition = run_simulation(
        config,
        network,
        threading.RLock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kwargs: None,
        uc_check=False,
    )
    assert (status, condition) == ("ok", "optimal")
    checks = []
    for count in (1, 2, 3):
        with given(count):
            check = process_uc.binary_check(
                network, config, solver_options={"threads": 1}
            )
        assert check["status"] == "ok", check["message"]
        assert check.pop("workers") == count
        check.pop("wall_time_s")
        checks.append(check)
    assert checks[0] == checks[1] == checks[2]
