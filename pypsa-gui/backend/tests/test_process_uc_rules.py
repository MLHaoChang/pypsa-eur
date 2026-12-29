# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which method, precision and time limit a plan with process units gets, without a solve."""

import pytest

from services.solver import process_uc as PU
from services.solver_service import SolverConfig
from tests.test_process_uc_solve_path import _process_net


@pytest.fixture
def base(monkeypatch):
    """Sets the time base of the network under test: a week, the full year or the long window."""

    def choose(name):
        monkeypatch.setattr(PU, "is_year_base", lambda n: name == "year")
        monkeypatch.setattr(PU, "is_window_base", lambda n: name == "window")
        return _process_net()

    return choose


def _with_a_turbine(n):
    n.add("Generator", "turbine", bus="el", p_nom=5.0, committable=True, p_min_pu=0.3)
    return n


@pytest.mark.parametrize(
    "name,relaxed", [("week", "linearised"), ("year", "plain"), ("window", "plain")]
)
def test_the_method_without_real_starts(base, name, relaxed):
    n = base(name)
    assert PU.relaxed_uc_mode(n) == relaxed
    assert PU.planning_uc_mode(n, SolverConfig(process_uc="relaxed")) == relaxed
    assert PU.relaxed_uc_mode(_with_a_turbine(n)) == "binary"


@pytest.mark.parametrize(
    "name,cfg,mode",
    [
        ("week", {}, "binary"),
        ("window", {}, "binary"),
        ("year", {}, "plain"),
        ("week", {"solve_strategy": "rolling"}, "linearised"),
        ("week", {"sclopf": True}, "linearised"),
        ("week", {"process_uc": "linearised"}, "linearised"),
        ("year", {"process_uc": "binary"}, "binary"),
        ("week", {"process_uc": "ranked"}, "binary"),
        ("week", {"process_uc": "real_only"}, "binary"),
    ],
)
def test_the_method_of_a_plan(base, name, cfg, mode):
    n = base(name)
    assert PU.planning_uc_mode(n, SolverConfig(**cfg)) == mode
    with PU.plan_as("plain"):
        assert PU.planning_uc_mode(n, SolverConfig(**cfg)) == "plain"


@pytest.mark.parametrize(
    "name,cfg,gap",
    [
        ("week", {}, 1e-4),
        ("window", {}, 1e-3),
        ("window", {"process_uc": "real_only"}, 1e-4),
        ("week", {"process_uc": "ranked"}, 1e-3),
        ("year", {}, 0.01),
        ("week", {"process_uc": "relaxed"}, 0.01),
        ("week", {"mip_gap": 0.02}, 0.02),
        ("week", {"mip_gap_chosen": True}, 0.01),
    ],
)
def test_the_precision_of_a_plan(base, name, cfg, gap):
    assert PU.plan_gap(base(name), SolverConfig(**cfg)) == gap


@pytest.mark.parametrize(
    "name,cfg,limit",
    [
        ("week", {}, 3600.0),
        ("year", {}, 0.0),
        ("week", {"process_uc": "ranked"}, 1800.0),
        ("week", {"process_uc": "binary"}, 0.0),
        ("week", {"process_uc": "relaxed"}, 0.0),
        ("week", {"mip_time_limit_s": 500}, 500.0),
        ("week", {"mip_time_limit_s": None}, 3600.0),
    ],
)
def test_the_time_limit_of_a_plan(base, monkeypatch, name, cfg, limit):
    n = base(name)
    assert PU.plan_time_limit(n, SolverConfig(**cfg)) == limit
    # With 200 seconds of the run left, only the app's own limits shrink.
    monkeypatch.setattr(PU.run_deadline, "left", lambda: 200.0)
    own = "mip_time_limit_s" in cfg and cfg["mip_time_limit_s"]
    assert PU.next_time_limit(n, SolverConfig(**cfg)) == (
        limit if own or not limit else 100.0
    )


@pytest.mark.parametrize(
    "cfg,may",
    [({}, True), ({"process_uc": "binary"}, False), ({"process_uc": "relaxed"}, False)],
)
def test_when_a_plan_may_fall_back(base, cfg, may):
    n = base("week")
    assert PU.may_fall_back(n, SolverConfig(**cfg)) is may
    assert not PU.may_fall_back(base("year"), SolverConfig(**cfg))
    assert not PU.may_fall_back(_with_a_turbine(n), SolverConfig(**cfg))
