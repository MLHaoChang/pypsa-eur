"""A plan with process units is made with real starts and stops, priced by a second solve, and falls back only
when no such plan is found (E1-30, part 2)."""

from dataclasses import replace

import pytest

from harness import solve_validity as V
from services.solver import process_uc as PU
from services.solver import real_starts as RS
from tests.test_process_uc_solve_path import _process_net, _run


def _record(n):
    return V.applied_record_of(n)


@pytest.fixture
def half_on():
    """Delivery 1.5 is below the unit's minimum product of 2 (0.4 x 10 x 0.5) and there is no tank to put the rest
    in: relaxed it runs "half on" for nothing, for real it can't run."""
    return _process_net(load=1.5, store=False)


@pytest.mark.live_solve
def test_auto_plans_with_real_starts_and_has_prices(reset_backend):
    n, (status, cond), state, lines = _run(_process_net())
    assert (status, cond) == ("ok", "optimal")
    u, p = n.links_t.status["hb"], n.links_t.p0["hb"]
    assert set(u.round(6).unique()) <= {0.0, 1.0}
    assert (p >= 0.4 * 10.0 * u - 1e-6).all()
    rec = _record(n)
    assert (rec["process_uc_mode"], rec["plan_method"], rec["prices"]) == (
        "binary",
        RS.REAL,
        V.FIXED_STARTS,
    )
    assert 0 <= rec["reached_gap"] <= PU.REAL_STARTS_GAP and "plan_why" not in rec
    assert (n.buses_t.marginal_price["el"] > 0).all()
    assert V.mip_price_limit(n, None) is None
    assert "price_limit" not in state["last_solve_settings"]
    assert (
        state["last_process_uc_check"] is None
    )  # nothing left to check: the plan is exact
    assert any("real starts and stops" in ln for ln in lines)
    # one plan, near enough: not compared with a second one, and its prices need no warning
    assert not any("for its sizes" in ln or "prices are not" in ln for ln in lines)


@pytest.mark.live_solve
def test_a_unit_below_its_minimum_stays_off_and_the_relaxed_method_is_a_setting(
    reset_backend, half_on
):
    n, (status, _), _, _ = _run(half_on.copy())
    assert status == "ok" and n.links_t.p0["hb"].max() == pytest.approx(0, abs=1e-6)
    real = n.objective
    n, (status, _), state, _ = _run(half_on.copy(), process_uc="linearised")
    assert status == "ok" and n.links_t.p0["hb"].max() > 1
    assert n.objective < real and _record(n)["process_uc_mode"] == "linearised"
    assert "plan_method" not in _record(n) and state["last_process_uc_check"]["flagged"]


def _first_solve(monkeypatch, *answers):
    """Replace the outcome of the on/off solves, in order; every other solve runs."""
    import linopy

    plain, left = linopy.Model.solve, list(answers)

    def solve(m, *a, **k):
        out = plain(m, *a, **k)
        if RS.whole_variables(m) and left and (answer := left.pop(0)):
            m.objective._value = float("nan")
            return answer
        return out

    monkeypatch.setattr(linopy.Model, "solve", solve)


@pytest.mark.live_solve
def test_no_plan_in_time_uses_the_relaxed_sizes_with_real_starts(
    reset_backend, monkeypatch
):
    best = _run(_process_net())[0].objective
    _first_solve(monkeypatch, ("ok", "time_limit"))
    n, (status, cond), state, _ = _run(_process_net())
    rec = _record(n)
    assert (status, cond) == ("ok", "optimal")
    assert (rec["plan_method"], rec["plan_why"], rec["process_uc_mode"]) == (
        RS.RELAXED_SIZES,
        "time_limit",
        "binary",
    )
    assert n.objective == pytest.approx(best, rel=2e-3)
    assert set(n.links_t.status["hb"].round(6).unique()) <= {0.0, 1.0}
    assert (
        rec["prices"] == V.FIXED_STARTS
        and rec["reached_gap"] >= 0
        and state["last_process_uc_check"] is None
    )


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "answer, why",
    [
        (("ok", "time_limit"), "time_limit"),
        (("warning", "infeasible"), "infeasible"),
    ],
)
def test_no_plan_at_all_falls_back_to_the_relaxed_one_and_checks_it(
    reset_backend, monkeypatch, half_on, answer, why
):
    relaxed = _run(half_on.copy(), process_uc="linearised")[0]
    cost, prices = relaxed.objective, relaxed.buses_t.marginal_price.copy()
    _first_solve(monkeypatch, answer, answer)
    n, (status, cond), state, lines = _run(half_on.copy())
    rec = _record(n)
    assert (status, cond) == ("ok", "optimal")
    assert (rec["plan_method"], rec["plan_why"], rec["process_uc_mode"]) == (
        RS.RELAXED,
        why,
        "linearised",
    )
    assert rec["linearized_unit_commitment"] and "reached_gap" not in rec
    assert n.objective == pytest.approx(cost)
    assert n.buses_t.marginal_price.round(4).equals(prices.round(4))
    assert state["last_process_uc_check"]["flagged"] is True
    assert any("no plan with real starts was found" in ln for ln in lines)


@pytest.mark.live_solve
def test_a_solve_the_user_stopped_starts_no_other(reset_backend, monkeypatch):
    _first_solve(monkeypatch, ("aborted", "user_interrupt"))
    _, (status, _), _, lines = _run(_process_net())
    assert status not in ("ok", "optimal")
    assert not any("for its sizes" in ln for ln in lines)


@pytest.mark.live_solve
@pytest.mark.parametrize("ok", [True, False])
def test_the_price_solve_sets_the_final_gap_only_when_it_fits(
    reset_backend, monkeypatch, ok
):
    """It solves the same plan again, a little cheaper: that cost is the plan's. A failed one changes nothing."""
    gap = RS.Gap(1000.0, 990.0)
    monkeypatch.setattr(RS, "solved_gap", lambda n: gap)
    monkeypatch.setattr(
        RS,
        "price_with_fixed_starts",
        lambda n, **kw: RS.FixedStarts(ok, 1000.0, 990.0, gap, None if ok else "x"),
    )
    n, (status, _), _, lines = _run(_process_net())
    assert status == "ok"
    assert _record(n)["reached_gap"] == pytest.approx(0.0 if ok else gap.relative)
    assert (_record(n).get("prices") == V.FIXED_STARTS) is ok
    assert any("prices are not available" in ln for ln in lines) is not ok


@pytest.mark.live_solve
def test_a_plan_that_breaks_a_ramp_limit_is_no_result_and_no_reason_for_the_old_method(
    reset_backend, monkeypatch
):
    from services.solver import ramp_limits

    monkeypatch.setattr(ramp_limits, "steps_above", lambda n: ["link “hb” rises"])
    _, (status, condition), _, lines = _run(_process_net())
    assert (status, condition) == ("error", ramp_limits.BROKEN)
    assert not any("for its sizes" in ln for ln in lines)
    assert any("breaks a ramp limit: link “hb” rises" in ln for ln in lines)


@pytest.mark.live_solve
def test_a_chosen_binary_plan_never_falls_back(reset_backend, monkeypatch):
    _first_solve(monkeypatch, ("warning", "infeasible"))
    n, (status, _), _, _ = _run(_process_net(), process_uc="binary")
    assert status not in ("ok", "optimal")


@pytest.mark.live_solve
def test_a_plan_far_from_the_best_one_is_compared_with_todays_sizes(
    reset_backend, monkeypatch
):
    best = _run(_process_net())[0].objective
    plain = RS.solved_gap
    monkeypatch.setattr(
        RS, "solved_gap", lambda n: RS.Gap((g := plain(n)).cost, g.cost * 0.9)
    )
    n, (status, _), _, lines = _run(_process_net())
    rec = _record(n)
    assert status == "ok" and n.objective == pytest.approx(best, rel=2e-3)
    assert rec["prices"] == V.FIXED_STARTS and rec["process_uc_mode"] == "binary"
    assert rec["reached_gap"] < 0.1  # the relaxed plan's cost is the better lower limit
    assert any("still 10.0% from the best one" in ln for ln in lines)


def test_a_stopped_plan_at_an_unknown_distance_is_compared_too(
    reset_backend, monkeypatch
):
    plain, solved = RS._found, []
    monkeypatch.setattr(RS, "solved_gap", lambda n: None)
    whole = RS.solve_plan

    def stopped(n, attempt, **kw):
        def once(mode):
            status, condition, kwargs = attempt(mode)
            solved.append(mode)
            return (
                (status, "time_limit", kwargs)
                if mode == "binary"
                else (status, condition, kwargs)
            )

        return whole(n, once, **kw)

    monkeypatch.setattr(RS, "solve_plan", stopped)
    n, (status, _), _, lines = _run(_process_net())
    assert status == "ok" and solved == ["binary", "linearised"] and plain(n, status)
    assert any("best one is not known" in ln for ln in lines)
    assert _record(n)["reached_gap"] < 0.1  # the relaxed plan's cost gives the bound


@pytest.mark.parametrize(
    "cfg, gap",
    [
        ({}, 1e-4),
        ({"process_uc": "ranked"}, 1e-3),
        ({"mip_gap": 0.01, "mip_gap_chosen": True}, 0.01),
        ({"mip_gap": 0.02}, 0.02),
        ({"mip_gap": 1e-5}, 1e-5),
        ({"process_uc": "linearised"}, 0.01),
    ],
)
def test_the_precision_is_the_apps_own_unless_somebody_chose_one(cfg, gap):
    from services.solver_service import SolverConfig, plan_uc

    n = _process_net()
    assert PU.plan_gap(n, SolverConfig(**cfg)) == gap
    assert plan_uc(n, SolverConfig(**cfg), {})[0]["mip_rel_gap"] == gap


def test_a_network_without_process_units_keeps_its_gap():
    from services.solver_service import SolverConfig

    n = _process_net()
    n.links["eh_process"] = False
    assert (
        PU.plan_gap(n, SolverConfig()) == 0.01
        and PU.planning_uc_mode(n, SolverConfig()) is None
    )


@pytest.mark.parametrize(
    "cfg, mode",
    [
        ({}, "binary"),
        ({"process_uc": "relaxed"}, "linearised"),
        ({"sclopf": True}, "linearised"),
        ({"solve_strategy": "rolling"}, "linearised"),
        ({"solve_strategy": "myopic", "multi_investment_periods": True}, "linearised"),
    ],
)
def test_real_starts_wherever_one_solve_covers_the_horizon(cfg, mode):
    from services.solver_service import SolverConfig

    assert PU.planning_uc_mode(_process_net(), SolverConfig(**cfg)) == mode


@pytest.mark.parametrize(
    "cfg, limit",
    [
        ({}, PU.REAL_STARTS_LIMIT_S),
        ({"mip_time_limit_s": 60}, 60),
        ({"process_uc": "binary"}, 0),
        ({"process_uc": "linearised"}, 0),
    ],
)
def test_only_a_plan_that_can_fall_back_gets_a_time_limit_by_itself(cfg, limit):
    from services.solver_service import SolverConfig, plan_uc

    n = _process_net()
    assert PU.plan_time_limit(n, SolverConfig(**cfg)) == limit
    assert plan_uc(n, SolverConfig(**cfg), {})[0].get("time_limit", 0) == limit


# ── the other solves use the plan's method ─────────────────────────────────


def _planned(mode):
    n = _process_net()
    n.meta[V.APPLIED_KEY] = V.applied_record(
        "highs", {}, {"linearized_unit_commitment": mode == "linearised"}, mode
    )
    return n


@pytest.mark.parametrize(
    "plan, setting, method",
    [
        ("binary", "auto", PU.REAL_ONLY),
        ("linearised", "auto", PU.RELAXED),
        ("plain", "auto", PU.RELAXED),
        ("binary", "linearised", "linearised"),
        ("linearised", "binary", "binary"),
    ],
)
def test_a_compared_solve_uses_the_plans_method(plan, setting, method):
    from services.solver_service import SolverConfig

    cfg = SolverConfig(process_uc=setting)
    assert RS.with_the_plans_method(_planned(plan), cfg).process_uc == method
    assert cfg.process_uc == setting


def test_without_a_record_or_process_units_the_settings_stay():
    from services.solver_service import SolverConfig

    chosen, cfg = SolverConfig(process_uc="linearised"), SolverConfig()
    assert RS.with_the_plans_method(_process_net(), chosen) is chosen
    n = _planned("binary")
    n.links["eh_process"] = False
    assert RS.with_the_plans_method(n, cfg) is cfg


@pytest.mark.live_solve
def test_a_compared_solve_without_real_starts_fails_instead_of_changing_the_method(
    reset_backend, monkeypatch, half_on
):
    no = ("warning", "infeasible")
    _first_solve(monkeypatch, no, no)
    n, (status, cond), _, lines = _run(half_on.copy(), process_uc=PU.REAL_ONLY)
    assert (status, cond) == ("warning", "infeasible")
    assert V.applied_record_of(n) is None
    assert any("no plan with real starts was found" in ln for ln in lines)


@pytest.mark.live_solve
def test_a_compared_solve_may_still_run_the_relaxed_sizes_for_real(
    reset_backend, monkeypatch
):
    _first_solve(monkeypatch, ("ok", "time_limit"))
    n, (status, _), _, _ = _run(_process_net(), process_uc=PU.REAL_ONLY)
    assert status == "ok" and _record(n)["plan_method"] == RS.RELAXED_SIZES


_UNIT = [
    "committable",
    "p_min_pu",
    "min_up_time",
    "min_down_time",
    "ramp_limit_up",
    "ramp_limit_down",
    "ramp_limit_start_up",
    "ramp_limit_shut_down",
]


@pytest.mark.live_solve
@pytest.mark.parametrize("window", [False, True])
@pytest.mark.parametrize("fails", [0, 1, 2])
def test_the_units_own_data_come_through_every_way_a_plan_is_made(
    reset_backend, monkeypatch, fails, window
):
    n = _process_net()
    n.links.loc["hb", ["ramp_limit_up", "ramp_limit_down"]] = 0.9
    if window:
        n.meta["time_base"] = PU.WINDOW_TIME_BASE
    before = n.links.loc["hb", _UNIT].copy()
    _first_solve(monkeypatch, *[("ok", "time_limit")] * fails)
    n, (status, _), _, _ = _run(n)
    assert status == "ok"
    assert _record(n)["plan_method"] == (RS.REAL, RS.RELAXED_SIZES, RS.RELAXED)[fails]
    assert _record(n)["process_uc_mode"] == (
        "binary" if fails < 2 else "plain" if window else "linearised"
    )
    assert n.links.loc["hb", _UNIT].equals(before) and "p_nom_opt" in n.links


def test_only_plans_with_process_units_read_out_of_date():
    from services.solver import solve_rules as R
    from services.solver_service import SolverConfig

    n = _process_net()
    assert "real_starts" in R.outdated(n, SolverConfig())
    R.record(n, SolverConfig())
    assert "real_starts" not in R.outdated(n, SolverConfig())
    for other in (
        SolverConfig(process_uc="linearised"),
        SolverConfig(process_uc="binary"),
    ):
        assert "real_starts" not in R.touching(n, other)
    n.links["eh_process"] = False
    assert "real_starts" not in R.touching(n, SolverConfig())


def test_the_switch_in_solver_settings_keeps_the_method_of_the_horizon(client):
    """Off is "relaxed": no commitment at all on a long window, where "linearised" would be far slower."""
    from services.solver_service import SolverConfig
    from project_templates import eh_templates as T

    url = "/api/simulation/solver_config"
    for value in ("relaxed", "auto"):
        put = client.put(url, json={"process_uc": value})
        assert put.status_code == 200, put.text
        assert client.get(url).json()["process_uc"] == value
    assert (
        client.put(url, json={"process_uc": "real_only"}).status_code == 422
    )  # the app's own
    n = T.BUILDERS["eh_concentrator_staged"]()
    assert PU.planning_uc_mode(n, SolverConfig()) == "binary"
    assert PU.planning_uc_mode(n, SolverConfig(process_uc="relaxed")) == "plain"


@pytest.mark.live_solve
@pytest.mark.parametrize("stopped", [False, True])
def test_a_line_sized_in_a_ring_is_found_with_real_starts(
    reset_backend, monkeypatch, stopped
):
    """The search in a ring solves the plan again and again: each time with real starts, and a stopped one proves
    nothing."""
    n = _process_net()
    n.add("Bus", ["a", "c"], v_nom=110.0, carrier="AC")
    n.buses.loc["el", "v_nom"] = 110.0
    n.generators.loc["grid", "bus"] = "a"
    n.add("Line", ["ac", "cel"], bus0=["a", "c"], bus1=["c", "el"], x=10.0, s_nom=3.0)
    size = {"s_nom": 2.0, "s_nom_max": 50.0, "capital_cost": 20.0}
    n.add("Line", "new", bus0="a", bus1="el", x=10.0, s_nom_extendable=True, **size)
    if stopped:
        whole = RS.solve_plan_of
        monkeypatch.setattr(
            RS,
            "solve_plan_of",
            lambda *a, **kw: replace(whole(*a, **kw), why="time_limit"),
        )
    n, (status, condition), _, lines = _run(n)
    assert status == "ok" and any("sized in a ring" in ln for ln in lines)
    assert condition == ("time_limit" if stopped else "optimal")
    assert _record(n)["process_uc_mode"] == "binary"
    flow = n.links_t.p0["hb"]
    assert not flow.between(1e-3, 4.0 - 1e-3).any()  # off, or at its minimum load
    assert (n.lines_t.p0.abs() <= n.lines.s_nom_opt + 1e-3).all().all()


# ── a process unit of several modules (GK A on #3416, ask 2) ──────────────────────────────────────


def _three_modules(ramp: bool):
    """The unit as 3 x 4 MW, for which PyPSA builds no linearised commitment."""
    n = _process_net(p_nom=12.0)
    n.links["p_nom_mod"] = 0.0
    n.links.loc["hb", "p_nom_mod"] = 4.0
    if ramp:
        n.links["ramp_limit_up"] = n.links["ramp_limit_down"] = 0.3
    return n


@pytest.mark.live_solve
@pytest.mark.parametrize("ramp", [False, True])
def test_a_unit_of_several_modules_never_falls_back(reset_backend, ramp):
    n = _three_modules(ramp)
    assert PU.modular_committable(n) == ["Link:hb"]
    from services.solver_service import SolverConfig

    assert not PU.may_fall_back(n, SolverConfig())


@pytest.mark.live_solve
@pytest.mark.parametrize("ramp", [False, True])
@pytest.mark.parametrize("far", [False, True])
def test_a_unit_of_several_modules_keeps_the_plan_that_was_found(
    reset_backend, monkeypatch, ramp, far
):
    if (
        far
    ):  # every plan counts as stopped far from the best one, which started the fallback
        monkeypatch.setattr(RS, "COMPARE_ABOVE", -1.0)
    n, (status, cond), _, lines = _run(_three_modules(ramp))
    rec = _record(n)
    assert (status, cond) == ("ok", "optimal"), lines[-5:]
    assert (rec["plan_method"], rec["process_uc_mode"]) == (RS.REAL, "binary")
    assert 0.0 <= rec["reached_gap"] <= PU.DEFAULT_GAP
    assert not any("without them" in ln for ln in lines)


@pytest.mark.live_solve
@pytest.mark.parametrize("ramp", [False, True])
def test_a_unit_of_several_modules_without_a_plan_in_time_says_so(
    reset_backend, monkeypatch, ramp
):
    _first_solve(monkeypatch, ("ok", "time_limit"))
    n, (status, cond), _, lines = _run(_three_modules(ramp))
    assert status not in ("ok", "optimal") and "time_limit" in str(cond), (status, cond)
    assert not any("linearized_unit_commitment" in ln for ln in lines)


@pytest.mark.live_solve
def test_without_real_starts_a_unit_of_several_modules_is_still_refused(reset_backend):
    _, (status, cond), _, _ = _run(_three_modules(False), process_uc=PU.RELAXED)
    assert (
        status == "error"
        and cond.startswith("linearised_modular_refused:")
        and "Link:hb" in cond
    )


# ── lines sized in a ring: the search compares plans with real starts only (GK A on #3416, ask 1) ──


def _ring(n):
    """Two lines of 3 MVA in a row to the unit, and a line beside them that the solve may build."""
    n.add("Bus", ["a", "c"], v_nom=110.0, carrier="AC")
    n.buses.loc["el", "v_nom"] = 110.0
    n.generators.loc["grid", "bus"] = "a"
    n.add("Line", ["ac", "cel"], bus0=["a", "c"], bus1=["c", "el"], x=10.0, s_nom=3.0)
    size = {"s_nom": 2.0, "s_nom_max": 50.0, "capital_cost": 20.0}
    n.add("Line", "new", bus0="a", bus1="el", x=10.0, s_nom_extendable=True, **size)
    return n


@pytest.mark.live_solve
def test_in_a_ring_a_plan_without_real_starts_does_not_win_over_one_with_them(
    reset_backend, monkeypatch
):
    """Without the line the unit can't reach its minimum load of 4 MW: that trial has no plan with real starts, and
    its relaxed plan, which looks cheaper, is no rival of the trial that builds the line."""
    n = _ring(_process_net(load=1.0))
    n.remove("Generator", "__lost_NH3")
    limits, plain = [], PU.options_for_next_trial
    monkeypatch.setattr(
        PU, "options_for_next_trial", lambda *a, **k: limits.append(1) or plain(*a, **k)
    )
    n, (status, condition), _, lines = _run(n)
    assert (
        len(limits) >= 2
    )  # ask 4: every solve of the search takes its limit from the time that is left
    rec = _record(n)
    assert (status, condition) == ("ok", "optimal"), lines[-5:]
    assert rec["process_uc_mode"] == "binary"
    assert (
        rec["plan_method"] in (RS.REAL, RS.RELAXED_SIZES)
        and rec.get("plan_why") is None
    )
    assert n.objective == pytest.approx(
        960.05, abs=0.01
    )  # 960.04 without real starts, the line smaller
    flow = n.links_t.p0["hb"]
    assert not flow.between(1e-3, 4.0 - 1e-3).any()  # off, or at its minimum load
    assert n.lines.s_nom_opt["new"] == pytest.approx(
        3.0, abs=1e-3
    )  # built for the minimum load


@pytest.mark.live_solve
def test_in_a_ring_the_search_as_a_whole_falls_back_when_no_trial_has_real_starts(
    reset_backend,
):
    n = _ring(
        _process_net(load=1.5, store=False)
    )  # below the minimum product at any size of the line
    n.remove("Generator", "__lost_NH3")
    n, (status, _), _, lines = _run(n)
    rec = _record(n)
    assert status == "ok", lines[-5:]
    assert rec["plan_method"] == RS.RELAXED and rec["plan_why"]
    assert any("searching once more without" in ln for ln in lines)


def _ring_too_small_for_the_unit():
    """As `_ring`, but the new line can't be built large enough for the unit's minimum load of 4 MW."""
    n = _ring(_process_net(load=1.0))
    n.remove("Generator", "__lost_NH3")
    n.lines.loc["new", "s_nom_max"] = 2.0
    return n


@pytest.mark.live_solve
def test_in_a_ring_a_search_that_ends_without_a_built_plan_is_run_again_without_real_starts(
    reset_backend,
):
    """GK A on 0823886e, ask 1: here the first search ends with `built_rings.NoPlan`, not with a failed solve."""
    n, (status, _), _, lines = _run(_ring_too_small_for_the_unit())
    rec = _record(n)
    assert status == "ok", lines[-5:]
    assert rec["plan_method"] == RS.RELAXED and rec["plan_why"] == "infeasible"
    assert any("searching once more without" in ln for ln in lines)
    assert n.objective == pytest.approx(959.89, abs=0.01)
    assert n.lines.s_nom_opt["new"] <= 2.0 + 1e-6
    assert (n.lines_t.p0.abs() <= n.lines.s_nom_opt + 1e-3).all().all()


@pytest.mark.live_solve
def test_in_a_ring_the_fallback_names_the_limit_where_a_trial_of_the_first_search_stopped(
    reset_backend, monkeypatch
):
    whole, asked = RS.solve_plan_of, []

    def stopped_once(n, cfg, *a, **kw):
        asked.append(cfg.process_uc)
        if len(asked) == 2:  # the first trial sizes the line freely and finds a plan
            return RS.Plan("warning", "time_limit", RS.REAL, "binary", {}, None, None, "time_limit")  # fmt: skip
        return whole(n, cfg, *a, **kw)

    monkeypatch.setattr(RS, "solve_plan_of", stopped_once)
    n, (status, _), _, lines = _run(_ring_too_small_for_the_unit())
    rec = _record(n)
    assert status == "ok", lines[-5:]
    assert set(asked) == {
        PU.REAL_ONLY
    }  # no trial of the first search fell back by itself
    assert rec["plan_method"] == RS.RELAXED and rec["plan_why"] == "time_limit"


def _no_plan(text):
    from services.solver import built_rings

    def size(solve):
        solve()
        raise built_rings.NoPlan(text)

    return size


def test_a_search_that_ends_without_a_built_plan_found_none_with_real_starts():
    """What `run_simulation` and the sizing loop both ask (`first_search`)."""
    from services.solver import built_rings

    failed = lambda: ("warning", "infeasible")  # noqa: E731
    assert RS.first_search(_no_plan("no size fits"), failed, lambda: "infeasible") == ("warning", "infeasible", "infeasible")  # fmt: skip
    assert RS.first_search(_no_plan(built_rings.STOPPED), failed, lambda: None) == ("warning", "time_limit", "time_limit")  # fmt: skip
    # A solve that stopped at its limit is why, whatever the search says at its end.
    stopped = lambda: ("warning", "time_limit")  # noqa: E731
    assert RS.first_search(_no_plan("no size fits"), stopped, lambda: "time_limit")[2] == "time_limit"  # fmt: skip


def test_a_search_names_the_first_trial_that_stopped_and_no_trial_that_found_a_plan_or_proved_none():
    from services.solver import built_rings

    def search(*trials):
        """A search over line sizes that tries `trials` in turn, (result, why) each, and builds no plan."""
        whys = []

        def size(trial):
            for got, why in trials:
                whys.append(why)
                trial_solve.got = got
                trial()
            raise built_rings.NoPlan("no size fits")

        def trial_solve():
            return trial_solve.got

        return RS.first_search(size, trial_solve, lambda: whys[-1])[2]

    found, none, stopped = (
        ("ok", "optimal"),
        ("warning", "infeasible"),
        ("warning", "time_limit"),
    )
    # A trial that proved there is no plan is not why; the one that stopped is, also when a later one stopped otherwise.
    assert (
        search((none, "infeasible"), (stopped, "time_limit"), (none, "infeasible"))
        == "time_limit"
    )
    assert search((stopped, "time_limit"), (stopped, "iteration_limit")) == "time_limit"
    # A trial that found a plan, stopped or not, is not why the search has none.
    assert search((found, "time_limit"), (none, "infeasible")) == "infeasible"
    # No trial stopped: what the last solve said, not the search's own word for its end.
    assert search((none, "infeasible_or_unbounded")) == "infeasible_or_unbounded"


@pytest.mark.parametrize("ended", [("ok", "optimal"), ("ok", "time_limit"), ("aborted", "aborted")])  # fmt: skip
def test_a_search_that_found_a_plan_or_was_stopped_by_the_user_is_not_run_again(ended):
    assert RS.first_search(lambda solve: solve(), lambda: ended, lambda: "time_limit") == (*ended, None)  # fmt: skip
