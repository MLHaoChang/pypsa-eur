# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Helper budgets change parallelism without changing the engineering results."""

import multiprocessing
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import highspy
import pytest

from services.adequacy import product_workers
from services.adequacy.product_reliability import product_reliability
from services.adequacy.product_system import read_system
from services.helper_share import given, split
from services.solver import process_uc
from tests.test_product_system import _hub
from tests.test_product_workers import few_worst_years  # noqa: F401


def _wait_for_release(_dispatch, release):
    # Keep tasks busy until all four crews have submitted their whole workload.
    deadline = time.monotonic() + 180
    while not release.exists():
        if time.monotonic() > deadline:
            raise TimeoutError("the four crews were never released")
        time.sleep(0.1)
    return os.getpid()


def test_four_crews_share_eight_processes(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 9)
    system = read_system(_hub())
    release = tmp_path / "release"
    existing = {p.pid for p in multiprocessing.active_children()}
    started = set()
    wait = product_workers.wait

    def count_processes():
        started.update(
            p.pid for p in multiprocessing.active_children() if p.pid not in existing
        )
        release.touch()
        assert len(started) == 8, f"four crews started {len(started)} helper processes"

    submitted = threading.Barrier(4, action=count_processes, timeout=30)

    def wait_after_submission(*args, **kwargs):
        if not release.exists():
            submitted.wait()
        return wait(*args, **kwargs)

    monkeypatch.setattr(product_workers, "wait", wait_after_submission)

    def work(count):
        with given(count), product_workers.Crew() as crew:
            assert crew.workers == 2
            return crew.on(system)(_wait_for_release, [release] * 3)

    with ThreadPoolExecutor(max_workers=4) as pool:
        groups = list(pool.map(work, split(9, 4, 8)))
    assert {pid for group in groups for pid in group} <= started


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


@pytest.fixture
def reset_highs_scheduler():
    # Other tests may have initialized HiGHS with a different thread count.
    highspy.Highs.resetGlobalScheduler(True)
    yield
    highspy.Highs.resetGlobalScheduler(True)


def test_ammonia_binary_checks_match(monkeypatch, reset_highs_scheduler):
    from project_templates import eh_templates
    from routers.projects import _solver_config_from_dict
    from services.solver_service import run_simulation

    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    template = "eh_ammonia_staged"
    network = eh_templates.BUILDERS[template]()
    config = _solver_config_from_dict(eh_templates.solver_config(template))
    config.solver_options["threads"] = 1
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
