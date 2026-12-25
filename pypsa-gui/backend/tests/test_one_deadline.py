"""The solves of one study share one deadline of 24 hours (RUNTIME-24H-1)."""

import pytest

from services.solver import process_uc as PU
from services.solver_service import SolverConfig, plan_uc
from tests.test_process_uc_solve_path import _process_net


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(PU.time, "monotonic", lambda: now[0])
    return now


def _limit(**cfg):
    return plan_uc(_process_net(), SolverConfig(**cfg), {})[0].get("time_limit")


def test_a_plan_on_its_own_keeps_its_limit():
    assert _limit() == 3600 and _limit(process_uc="ranked") == 1800


def test_the_worst_case_of_a_study_ends_at_its_deadline(clock):
    """Every solve uses up its limit, twice: the first plan and the one with the relaxed sizes."""
    with PU.one_deadline(30):
        limits = []
        for i in range(30):
            limits.append(_limit(process_uc="auto" if i == 0 else "ranked"))
            clock[0] += 2 * limits[-1]
    assert limits[0] == pytest.approx(24 * 60)
    assert clock[0] - 1000 == pytest.approx(24 * 3600)


def test_time_that_is_not_used_goes_to_the_later_solves(clock):
    with PU.one_deadline(30):
        first = _limit(process_uc="ranked")
        for _ in range(9):
            clock[0] += 60
            _limit(process_uc="ranked")
        assert _limit(process_uc="ranked") == 1800 > first


def test_past_the_deadline_a_solve_still_has_a_limit(clock):
    with PU.one_deadline(1):
        clock[0] += 25 * 3600
        assert _limit() == _limit() == 60


def test_a_limit_of_the_users_own_stays_and_the_next_study_starts_anew(clock):
    with PU.one_deadline(1000):
        assert _limit(mip_time_limit_s=7200) == 7200
        assert (
            "time_limit"
            not in plan_uc(_process_net(), SolverConfig(process_uc="linearised"), {})[0]
        )
    assert _limit() == 3600


def test_an_energy_hub_study_has_one(monkeypatch):
    from services.adequacy import eh_study as S
    from tests.test_eh_study_live_step_count import _run

    seen, plain = [], S._STAGE_HANDLERS["ens_solve"]

    def ens(st):
        seen.append(PU._CHAIN.get().solves_left)
        plain(st)

    monkeypatch.setitem(S._STAGE_HANDLERS, "ens_solve", ens)
    _run(budget_solves=7)
    assert seen == [7] and PU._CHAIN.get() is None
