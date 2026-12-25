# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Several cores give the product simulation the result of one (``product_workers``)."""

from __future__ import annotations

import multiprocessing
import threading
import time
from dataclasses import replace

import numpy as np
import pytest
from tests.test_product_system import _hub

from services.adequacy import product_workers as W
from services.adequacy.mc import BatchStopped
from services.adequacy.product_range import worst_years
from services.adequacy.product_reliability import product_reliability
from services.adequacy.product_system import read_system


@pytest.fixture(autouse=True)
def few_worst_years(monkeypatch):
    """The years begun in the worst state take most of a small study's time, and ``test_product_range`` tests them."""
    monkeypatch.setitem(worst_years.__kwdefaults__, "starts", 3)
    monkeypatch.setitem(worst_years.__kwdefaults__, "runs", 3)


def _name(dispatch, task) -> tuple:
    return task, multiprocessing.current_process().name, id(dispatch)


def _fails(_dispatch, task):
    if task == 3:
        raise ZeroDivisionError("year 3")
    return task


def _sleeps(_dispatch, _task):
    time.sleep(60)


def test_the_result_does_not_depend_on_the_cores():
    n = _hub(300.0, outage_rate_value=0.02, outage_rate_basis="FOR", mttr_hours=30.0)
    one, three = (
        product_reliability(n, looks=(25,), seed=8, workers=k) for k in (1, 3)
    )
    assert one == three
    assert one["periods"]["ALL"]["products"]["h2"]["in_time"]["share"] < 1.0


def test_the_answers_come_in_the_order_of_the_tasks():
    system = read_system(_hub())
    with W.Crew(2) as crew:
        found = crew.on(system)(_name, range(20))
    assert [x[0] for x in found] == list(range(20))
    assert not any(x[1] == "MainProcess" for x in found)
    with W.Crew(1) as crew:
        spread = crew.on(system)
        found = spread(_name, range(3)) + spread(_name, range(2))
        assert {x[1] for x in found} == {"MainProcess"}
        # The plans made for a system are used again, also when only its failure data differ.
        machines = tuple(replace(m, q=0.5, mttr_hours=9.0) for m in system.machines)
        found += crew.on(replace(system, machines=machines))(_name, [0])
        assert len({x[2] for x in found}) == 1
        other = replace(system, demand={b: 2 * x for b, x in system.demand.items()})
        crew.on(other)(_name, [0])
        assert not W._KNOWN and len(crew.known) == 1
        (used,) = crew.known.values()
        np.testing.assert_array_equal(
            *(max(x.demand.values(), key=np.max) for x in (used.system, other))
        )
    assert not crew.known


def test_two_studies_at_once_in_one_process_do_not_meet():
    """Each in a thread of the app, on one core: they shared one solver, and the process could crash."""
    n = _hub(300.0, outage_rate_value=0.02, outage_rate_basis="FOR", mttr_hours=30.0)
    alone = product_reliability(n, looks=(5,), seed=8, workers=1)
    found: list = []

    def study() -> None:
        found.append(product_reliability(n, looks=(5,), seed=8, workers=1))

    threads = [threading.Thread(target=study) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert found == [alone] * 3


def test_a_stop_on_one_core_ends_the_work_within_a_year():
    stop, years = threading.Event(), []

    def follow(dispatch, _task):
        for _year in range(5):
            dispatch.run({}, np.arange(24))
            years.append(1)
            stop.set()

    with pytest.raises(BatchStopped):
        with W.Crew(1, stop) as crew:
            crew.on(read_system(_hub()))(follow, [0])
    assert len(years) == 1


@pytest.mark.parametrize("workers", [1, 2])
def test_a_fault_in_one_year_ends_the_work(workers):
    with pytest.raises(ZeroDivisionError, match="year 3"):
        with W.Crew(workers) as crew:
            crew.on(read_system(_hub()))(_fails, range(10))
    assert not multiprocessing.active_children()


def test_a_stop_leaves_no_process_behind():
    stop = threading.Event()
    threading.Timer(3.0, stop.set).start()
    begun = time.monotonic()
    with pytest.raises(BatchStopped):
        with W.Crew(2, stop) as crew:
            crew.on(read_system(_hub()))(_sleeps, range(4))
    assert not multiprocessing.active_children()
    assert time.monotonic() - begun < 40


def test_one_core_stays_free(monkeypatch):
    for count, used in ((8, 7), (1, 1), (None, 1)):
        monkeypatch.setattr(W.os, "cpu_count", lambda count=count: count)
        assert W.cores() == W.Crew().workers == used
    with pytest.raises(ValueError, match="at least one core"):
        W.Crew(0)
