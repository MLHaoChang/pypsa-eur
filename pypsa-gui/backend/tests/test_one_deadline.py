"""The solves of one study share one deadline of 24 hours (RUNTIME-24H-1)."""

import pytest

from services.solver import process_uc as PU
from services.solver import run_deadline
from services.solver_service import SolverConfig, plan_uc
from tests.test_process_uc_solve_path import _process_net


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(run_deadline, "_now", lambda: now[0])
    return now


def _limit(**cfg):
    return plan_uc(_process_net(), SolverConfig(**cfg), {})[0].get("time_limit")


def test_a_plan_on_its_own_keeps_its_limit():
    assert _limit() == 3600 and _limit(process_uc="ranked") == 1800


def test_the_worst_case_of_a_study_ends_at_its_deadline(clock):
    """Every solve uses up its limit, twice: the first plan and the one with the relaxed sizes."""
    with PU.one_study(30):
        limits = []
        for i in range(30):
            limits.append(_limit(process_uc="auto" if i == 0 else "ranked"))
            clock[0] += 2 * limits[-1]
    # The main plan keeps its hour; the others share the 22 hours left.
    assert limits[0] == 3600 and limits[1] == pytest.approx(22 * 3600 / 29 / 2)
    assert clock[0] - 1000 == pytest.approx(24 * 3600)


def test_a_study_joins_the_clock_of_the_run_around_it(clock):
    with run_deadline.one_run(5000.0):
        with PU.one_study(30):
            assert _limit() == 2500
        assert _limit(process_uc="ranked") == 1800
        clock[0] += 4000
        assert _limit() == 500


def test_time_that_is_not_used_goes_to_the_later_solves(clock):
    with PU.one_study(30):
        _limit()
        first = _limit(process_uc="ranked")
        for _ in range(9):
            clock[0] += 60
            _limit(process_uc="ranked")
        assert _limit(process_uc="ranked") == 1800 > first


def test_past_the_deadline_a_solve_still_has_a_limit(clock):
    with PU.one_study(1):
        clock[0] += 25 * 3600
        assert _limit() == _limit() == 60


def test_a_limit_of_the_users_own_stays_and_the_next_study_starts_anew(clock):
    with PU.one_study(1000):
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
        seen.append(PU._STUDY.get().solves_left)
        plain(st)

    monkeypatch.setitem(S._STAGE_HANDLERS, "ens_solve", ens)
    _run(budget_solves=7)
    assert seen == [7] and PU._STUDY.get() is None


@pytest.mark.parametrize(
    "process_uc, gap", [("auto", 1e-3), ("ranked", 1e-3), ("real_only", 1e-4)]
)
def test_the_long_window_is_planned_to_a_tenth_of_a_percent(process_uc, gap):
    """The comparison site of an investment case, "real_only", keeps the finer gap."""
    n = _process_net()
    n.meta["time_base"] = PU.WINDOW_TIME_BASE
    assert PU.plan_gap(n, SolverConfig(process_uc=process_uc)) == gap
    assert PU.plan_time_limit(n, SolverConfig()) == 3600


def test_each_solve_of_a_search_gets_what_the_run_has_left(monkeypatch):
    """GK A on #3416, ask 4: with the first solve's limit for every solve of a search in a ring, a site with four lines
    to size ended after 25 hours."""
    from services.solver import process_uc as PU
    from services.solver import run_deadline
    from services.solver_service import SolverConfig
    from tests.test_process_uc_solve_path import _process_net

    now = [0.0]
    monkeypatch.setattr(run_deadline, "_now", lambda: now[0])
    n, cfg, day = _process_net(), SolverConfig(), 24 * 3600.0
    with run_deadline.one_run(day):
        first = PU.next_time_limit(n, cfg)
        assert first == PU.REAL_STARTS_LIMIT_S
        options, solves = {"time_limit": first, "mip_rel_gap": 1e-4}, 0
        while run_deadline.left() > 0:
            limit = PU.options_for_next_trial(n, cfg, options)["time_limit"]
            assert limit <= max(PU._LEAST_S, run_deadline.left() / 2)
            now[0] += (
                1.5 * limit
            )  # a plan can take two on/off solves; here the second ends early
            solves += 1
        assert solves > 16 and now[0] <= day + 2 * PU._LEAST_S
        # The user's own limit stays, and options without a limit stay as they are.
        own = SolverConfig(mip_time_limit_s=3600)
        assert PU.options_for_next_trial(n, own, {"time_limit": 3600.0}) == {
            "time_limit": 3600.0
        }
        assert PU.options_for_next_trial(n, cfg, {"mip_rel_gap": 1e-4}) == {
            "mip_rel_gap": 1e-4
        }
