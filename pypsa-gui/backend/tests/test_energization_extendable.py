"""E8-12: a connection schedule in MW limits a link the solve sizes, not a fraction of the size it picks.

The network of the issue: 60 EUR/MWh on the grid, 90 EUR/MWh on site, a 100 MW load, an import link the solve
may size up to 100 MW at 50,000 EUR/MW a year. Import is always worth its link, so only the schedule limits it.
"""

from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import energization as en
from services.solver import solve_rules
from services.solver_service import SolverConfig, run_simulation

LINK = "import"


def network(schedule=30.0, periods=None, hours=24, **link):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    if periods:
        n.set_snapshots(
            pd.MultiIndex.from_product(
                [periods, n.snapshots], names=["period", "timestep"]
            )
        )
        n.investment_periods = periods
        n.investment_period_weightings["years"] = 10.0
        n.investment_period_weightings["objective"] = 10.0
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = 8760.0 / hours
    for bus in ("grid", "site"):
        n.add("Bus", bus)
    n.add("Generator", "market", bus="grid", p_nom=1000.0, marginal_cost=60.0)
    n.add("Generator", "onsite", bus="site", p_nom=1000.0, marginal_cost=90.0)
    n.add("Load", "load", bus="site", p_set=100.0)
    kw = {
        "p_nom_extendable": True,
        "p_nom": 0.0,
        "p_nom_max": 100.0,
        "capital_cost": 50_000.0,
        **link,
    }
    n.add("Link", LINK, bus0="grid", bus1="site", **kw)
    n.links["eh_role"] = "grid_import"
    if schedule is not None:
        n.links_t[en.ATTR] = pd.DataFrame(
            {LINK: np.broadcast_to(schedule, len(n.snapshots))}, index=n.snapshots
        )
    return n


def solve(n, **cfg):
    status, condition = run_simulation(
        SolverConfig(**cfg),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **kw: None,
    )
    assert status in ("ok", "optimal"), condition
    return n.links_t.p0[LINK]


@pytest.mark.parametrize(
    "link",
    [
        {"p_nom": 0.0},
        {"p_nom": 20.0},
        {"p_nom": 60.0},
        {"p_nom_min": 80.0},
        {"p_nom_extendable": False, "p_nom": 100.0},
    ],
)
def test_the_import_peaks_at_the_schedule(link):
    flow = solve(network(**link))
    assert flow.max() == pytest.approx(30.0) and flow.min() == pytest.approx(30.0)


def test_the_links_own_limit_still_binds_below_the_schedule():
    n = network(p_nom_min=100.0, p_max_pu=0.2)
    assert solve(n).max() == pytest.approx(20.0)


def test_an_hour_without_a_schedule_value_is_free():
    e = np.full(24, 30.0)
    e[5] = np.nan
    flow = solve(network(e, p_nom_min=100.0))
    assert flow.iloc[5] == pytest.approx(100.0)
    assert np.allclose(np.delete(flow.to_numpy(), 5), 30.0)


def test_a_negative_schedule_value_allows_no_import():
    assert solve(network(-5.0, p_nom_min=40.0)).abs().max() == pytest.approx(0.0)


def test_reverse_flow_is_not_scheduled():
    """The schedule is an import limit: with power cheaper on site, the link exports past it, as a fixed link does."""
    flows = {}
    for ext in (True, False):
        n = network(
            p_nom_extendable=ext,
            p_nom=0.0 if ext else 100.0,
            p_nom_min=100.0 if ext else 0.0,
            p_min_pu=-1.0,
        )
        (
            n.generators.loc["market", "marginal_cost"],
            n.generators.loc["onsite", "marginal_cost"],
        ) = 90.0, 60.0
        n.add("Load", "town", bus="grid", p_set=80.0)
        flows[ext] = solve(n).to_numpy()
    assert np.allclose(flows[True], -80.0) and np.allclose(flows[True], flows[False])


@pytest.mark.parametrize("strategy", ["full", "myopic"])
def test_each_period_has_its_own_limit(strategy):
    # 100 MW from the start: a myopic run would else build the 30 MW of its first period and keep them.
    e = np.repeat([30.0, 70.0], 24)
    flow = solve(
        network(
            e, p_nom_min=100.0, periods=[2030, 2040], lifetime=50.0, build_year=2030
        ),
        multi_investment_periods=True,
        solve_strategy=strategy,
    )
    assert flow.loc[2030].max() == pytest.approx(30.0) and flow.loc[
        2040
    ].max() == pytest.approx(70.0)


@pytest.mark.parametrize("entered", [0.0, 40.0])
def test_the_steps_of_a_link_are_held_to_the_schedule_together(entered):
    """10 MW in 2030 and 20 MW in 2040 (each step its own link in the solve) beside what is there, with a schedule
    below their sum in 2040. A step alone may use its whole size."""
    e = np.repeat([entered + 10.0, entered + 25.0], 24)
    n = network(e, periods=[2030, 2040], p_nom=entered, lifetime=50.0, build_year=2030)
    n.meta["vintage_bounds"] = {
        "Link": {
            LINK: {
                "2030": {"p_nom_min": 10.0, "p_nom_max": 10.0},
                "2040": {"p_nom_min": 20.0, "p_nom_max": 20.0},
            }
        }
    }
    seen = {}
    real = en.schedule_rows

    def spy(m, snapshots):
        real(m, snapshots)
        seen["steps"] = [x for x in m.links.index if x.startswith(f"{LINK}@")]

    en.schedule_rows = spy
    try:
        solve(n, multi_investment_periods=True)
    finally:
        en.schedule_rows = real
    assert seen["steps"] == [f"{LINK}@2030", f"{LINK}@2040"]
    # The site load less its own generation is what came through the parent and its steps.
    total = 100.0 - n.generators_t.p["onsite"]
    assert total.loc[2030].max() == pytest.approx(entered + 10.0)
    assert total.loc[2040].max() == pytest.approx(entered + 25.0)


def test_the_steps_of_a_fixed_link_do_not_take_a_share_of_their_size():
    """40 MW there until 2040 and a step of 30 MW from then, 20 MW energized throughout. As a share of the 40 MW the
    schedule is 0.5, and a step that copied it would carry 15 MW."""
    n = network(
        20.0,
        periods=[2030, 2040],
        p_nom_extendable=False,
        p_nom=40.0,
        lifetime=10.0,
        build_year=2030,
    )
    n.meta["vintage_bounds"] = {
        "Link": {LINK: {"2040": {"p_nom_min": 30.0, "p_nom_max": 30.0}}}
    }
    solve(n, multi_investment_periods=True)
    total = 100.0 - n.generators_t.p["onsite"]
    assert total.loc[2030].max() == pytest.approx(20.0)
    assert total.loc[2040].max() == pytest.approx(20.0)


def test_a_fixed_link_and_its_fixed_steps_are_held_to_the_schedule_together():
    """20 MW there and a step of 30 MW beside it: each within 30 MW, but not their sum."""
    n = network(30.0, periods=[2030, 2040], p_nom_extendable=False, p_nom=20.0)
    n.meta["vintage_bounds"] = {
        "Link": {LINK: {"2030": {"p_nom_min": 30.0, "p_nom_max": 30.0}}}
    }
    step = f"{LINK}@2030"
    n.add("Link", step, bus0="grid", bus1="site", p_nom=30.0)
    [(link, members, e)] = en.scheduled_groups(n, n.snapshots)
    assert (link, members) == (LINK, [LINK, step]) and (e == 30.0).all()
    n.links.loc[step, "p_nom"] = 10.0
    assert en.scheduled_groups(n, n.snapshots) == []


@pytest.mark.parametrize(
    "periods,bounds,steps",
    [(None, True, False), ([2030, 2040], False, False), ([2030, 2040], True, True)],
)
def test_only_size_limits_in_a_network_with_periods_split_a_link(
    periods, bounds, steps
):
    n = network(periods=periods)
    if bounds:
        n.meta["vintage_bounds"] = {
            "Link": {LINK: {"2030": {"p_nom_min": 0.0, "p_nom_max": 60.0}}}
        }
    assert en.built_in_steps(n, LINK) is steps


def test_a_fixed_link_of_no_size_keeps_its_own_limit():
    n = network(p_nom_extendable=False, p_nom=0.0)
    en.apply_energization(n)
    assert LINK not in n.links_t.p_max_pu.columns


def test_a_mixed_integer_solve_holds_the_schedule_and_has_no_shadow_price():
    n = network(p_nom_min=100.0)
    n.generators["committable"] = [False, True]
    fn = en.wrap_lp(n, None)
    status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
    assert status == "ok" and n.links_t.p0[LINK].max() == pytest.approx(30.0)
    en.add_schedule_duals(n)
    mu = n.links_t.mu_upper
    assert LINK not in mu.columns or (mu[LINK] == 0.0).all()


def test_a_network_not_solved_yet_has_no_shadow_price_to_add():
    n = network()
    en.add_schedule_duals(n)
    n.optimize.create_model()
    en.schedule_rows(n, n.snapshots)
    assert f"{en.ROW}-{LINK}" in n.model.constraints
    en.add_schedule_duals(n)
    assert n.links_t.mu_upper.empty


def test_a_rolling_run_holds_the_schedule_in_every_window():
    e = np.tile([30.0, 45.0], 12)
    n = network(e, p_nom_extendable=False, p_nom=100.0)
    flow = solve(n, solve_strategy="rolling", rolling_horizon=8, rolling_overlap=2)
    assert np.allclose(flow, e)


def test_the_rows_are_in_mw_under_an_objective_scale():
    assert solve(
        network(p_nom_min=100.0), user_objective_scale=1e-3
    ).max() == pytest.approx(30.0)


def test_a_link_is_limited_once():
    """An extendable link by the row and never through p_max_pu; a fixed link through p_max_pu and never by a row."""
    for ext in (True, False):
        n = network(p_nom_extendable=ext, p_nom=60.0)
        undo = en.apply_energization(n)
        assert (LINK in n.links_t.p_max_pu.columns) is not ext
        n.optimize.create_model()
        en.schedule_rows(n, n.snapshots)
        assert (f"{en.ROW}-{LINK}" in n.model.constraints) is ext
        undo()
        assert LINK not in n.links_t.p_max_pu.columns


def test_the_emergency_dispatch_holds_the_schedule():
    """The co-optimised contingency dispatch has its own import variable. With the diesel out, a 4 MW schedule on a
    20 MW link leaves 6 of the 10 MW critical load unserved, whether the solve sizes the link or not."""
    from services.solver import contingency_dispatch as cd
    from tests.test_contingency_dispatch import VOLL, _site

    loss = cd.Scenario("diesel out", "unit_trip", (("Generator", "diesel"),), 1.0, 8.0)
    for ext in (True, False):
        n = _site()
        n.links.loc[
            "import", ["p_nom_extendable", "p_nom_min", "p_nom_max", "efficiency"]
        ] = [ext, 20.0, 20.0, 0.8]
        n.links_t[en.ATTR] = pd.DataFrame({"import": 5.0}, index=n.snapshots)
        en.apply_energization(n)
        fn = en.wrap_lp(n, cd.wrap(n, None, [loss], critical_loads=["dc"], voll=VOLL))
        status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
        assert status == "ok"
        out = cd.result(n, [loss], critical_loads=["dc"], voll=VOLL)["scenarios"][
            "diesel out"
        ]
        assert out["expected_shortfall_mwh_per_yr"] == pytest.approx(8 * 6.0), ext


def test_the_hours_the_schedule_binds_have_a_shadow_price_on_a_sized_link():
    """A fixed link's schedule is in PyPSA's own limit, so its dual is in mu_upper; a sized link reads the same."""
    mu = {}
    for ext in (True, False):
        n = network(
            np.repeat([30.0, 200.0], 12),
            p_nom=100.0,
            p_nom_min=100.0,
            p_nom_extendable=ext,
        )
        n.loads.loc["load", "p_set"] = 80.0
        solve(n, user_objective_scale=1e-2)
        mu[ext] = n.links_t.mu_upper[LINK].to_numpy()
    # One more MW of the schedule saves 30 EUR/MWh for the 365 hours each snapshot stands for.
    assert np.allclose(np.abs(mu[True][:12]), 30.0 * 365.0) and np.allclose(
        mu[True][12:], 0.0
    )
    assert np.allclose(mu[True], mu[False])


def test_the_schedules_shadow_price_is_added_to_the_links_own():
    """The link's own limit binds in the first half and the schedule in the second."""
    own = pd.Series(np.repeat([0.2, 1.0], 12), index=network().snapshots)
    mu = {}
    for ext in (True, False):
        n = network(p_nom=100.0, p_nom_min=100.0, p_nom_extendable=ext, p_max_pu=own)
        solve(n)
        mu[ext] = n.links_t.mu_upper[LINK].to_numpy()
    assert np.allclose(np.abs(mu[False]), 30.0 * 365.0)
    assert np.allclose(mu[True], mu[False])


def test_an_earlier_solves_shadow_price_is_replaced_not_added_to():
    """A network is solved again and again: the price is that of the last solve alone."""
    n = network(p_nom=100.0, p_nom_min=100.0)
    n.links_t.mu_upper = pd.DataFrame({LINK: 999.0}, index=n.snapshots)
    for _ in range(2):
        solve(n)
        assert np.allclose(np.abs(n.links_t.mu_upper[LINK]), 30.0 * 365.0)
    # A schedule that no longer binds leaves nothing of the price before.
    n.loads.loc["load", "p_set"] = 80.0  # below the link's own limit
    n.links_t[en.ATTR][LINK] = 200.0
    solve(n)
    assert np.allclose(n.links_t.mu_upper[LINK], 0.0)


def test_the_shadow_price_of_a_link_built_in_steps_is_a_fixed_links():
    """The steps' outputs are summed onto the link when they are merged back, so the price is counted once."""
    mu = {}
    for steps in (True, False):
        n = network(
            periods=[2030, 2040],
            p_nom_extendable=steps,
            p_nom=0.0 if steps else 100.0,
            lifetime=50.0,
            build_year=2030,
        )
        if steps:
            n.meta["vintage_bounds"] = {
                "Link": {
                    LINK: {
                        "2030": {"p_nom_min": 60.0, "p_nom_max": 60.0},
                        "2040": {"p_nom_min": 40.0, "p_nom_max": 40.0},
                    }
                }
            }
        solve(n, multi_investment_periods=True)
        mu[steps] = n.links_t.mu_upper[LINK].to_numpy()
    assert np.allclose(np.abs(mu[False]), 30.0 * 365.0 * 10.0)
    assert np.allclose(mu[True], mu[False])


@pytest.mark.parametrize("fixed_sizes", ["off", "nameplate"])
def test_a_run_solved_in_windows_reports_no_shadow_price_of_the_schedule(fixed_sizes):
    """Only the last window's model is left: its prices beside zeros for the other hours would be wrong."""
    n = network(np.tile([30.0, 45.0], 12), p_nom=100.0, p_nom_min=100.0)
    solve(
        n,
        solve_strategy="rolling",
        rolling_horizon=8,
        rolling_overlap=2,
        fixed_sizes=fixed_sizes,
    )
    mu = n.links_t.mu_upper
    assert LINK not in mu.columns or (mu[LINK] == 0.0).all()


def test_a_scheduled_link_out_of_service_does_not_stop_the_solve():
    n = network(active=False)
    n.add("Link", "second", bus0="grid", bus1="site", p_nom=5.0)
    solve(n)
    assert n.links_t.p0["second"].max() == pytest.approx(5.0)


def test_the_island_study_solves_its_copies_with_the_rows(monkeypatch):
    """The base case and a case with an outage, whose own rows are left out here."""
    from services.solver import island as I

    peaks = []

    def solve_copy(c, extra, **kw):
        status = c.optimize(solver_name="highs", extra_functionality=extra, **kw)
        peaks.append(float(c.links_t.p0[LINK].max()))
        return status

    monkeypatch.setattr(I, "island_extra_functionality", lambda island: None)
    out = I.island_study(
        network(),
        {"requirements": {"scenarios": [], "values": {}}},
        scenarios=["seamless"],
        solve=solve_copy,
    )
    assert peaks == [pytest.approx(30.0)] * 2, out


def test_the_template_check_solves_with_the_rows(monkeypatch):
    import pathlib
    import sys

    sys.path.insert(
        0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates")
    )
    import _build

    seen = []
    real = en.schedule_rows
    monkeypatch.setattr(
        en, "schedule_rows", lambda n, s: (seen.append(LINK), real(n, s))
    )
    _build._verify_feasible(network(), "test")
    assert seen == [LINK]


def _agreement_with_a_fee():
    from datetime import date

    from models.commercial import ConnectionAgreement, TariffItem, TariffPeriod

    fee = TariffItem(
        id="cap_fee",
        kind="capacity",
        unit="per_kw_year",
        periods=[TariffPeriod(name="all", rate=5.0)],
    )
    agreement = ConnectionAgreement(
        kind="firm",
        import_cap_mw=80.0,
        available_from=date(2030, 1, 1),
        capacity_fee=fee,
    )
    return {
        "commercial": {
            "poc_link": LINK,
            "connection": agreement.model_dump(mode="json"),
        }
    }


def test_a_firm_agreement_with_a_connection_fee_keeps_the_schedule():
    """The fee makes a fixed connection extendable for the solve, up to the contract's 80 MW: the row holds it, and
    not 30/100 of whatever size it takes."""
    n = network(p_nom_extendable=False, p_nom=100.0, capital_cost=0.0)
    assert solve(n, **_agreement_with_a_fee()).max() == pytest.approx(30.0)


# ── which stored plans read out of date (finance on #3099) ───────────────────


def _reached(n, cfg=None):
    return "schedule_on_sized_link" in solve_rules.touching(n, cfg)


def test_a_plan_of_a_sized_link_with_a_schedule_reads_out_of_date_until_solved_again():
    """From before, it bought 100 MW and cost 57.56 million EUR; held to the 30 MW schedule, 30 MW and 72.456."""
    n = network()
    assert solve_rules.outdated(n, SolverConfig()) == ("schedule_on_sized_link",)
    solve(n)
    assert n.links.at[LINK, "p_nom_opt"] == pytest.approx(30.0)
    assert solve_rules.outdated(n, SolverConfig()) == ()


@pytest.mark.parametrize(
    "schedule, link",
    [
        (30.0, {"p_nom_extendable": False, "p_nom": 50.0}),  # held before too
        (None, {}),
        (float("nan"), {}),
        (30.0, {"active": False}),
    ],
)
def test_a_plan_the_schedule_does_not_change_stays_current(schedule, link):
    assert not _reached(network(schedule, **link), SolverConfig())


def test_a_fixed_link_that_the_solve_builds_in_steps_reads_out_of_date():
    n = network(periods=[2030, 2040], p_nom_extendable=False, p_nom=20.0)
    assert not _reached(n)
    n.meta["vintage_bounds"] = {
        "Link": {LINK: {"2030": {"p_nom_min": 0.0, "p_nom_max": 60.0}}}
    }
    assert _reached(n)


def test_a_fixed_link_that_an_agreement_with_a_fee_sizes_reads_out_of_date():
    n = network(p_nom_extendable=False, p_nom=100.0)
    with_fee = _agreement_with_a_fee()
    assert _reached(n, SolverConfig(**with_fee))
    with_fee["commercial"]["connection"]["capacity_fee"] = None
    assert not _reached(n, SolverConfig(**with_fee))


def test_a_security_constrained_run_holds_the_schedule():
    """Two parallel lines from the import to the load, one of them out in each contingency."""
    n = network(p_nom_min=100.0)
    n.add("Bus", "hall")
    n.loads.loc["load", "bus"] = "hall"
    n.buses["v_nom"] = 110.0
    for name in ("a", "b"):
        n.add("Line", name, bus0="site", bus1="hall", s_nom=200.0, x=0.1, r=0.01)
    assert solve(n, sclopf=True, sclopf_include_all_lines=True).max() == pytest.approx(
        30.0
    )


@pytest.mark.parametrize(
    "strategy",
    [{}, {"solve_strategy": "rolling", "rolling_horizon": 8, "rolling_overlap": 2}],
)
def test_a_fixed_size_run_of_a_sized_link_holds_the_schedule(strategy):
    """A fixed-size run holds the size by equal bounds and leaves the link extendable, so the row is what limits it,
    in every window of an operational run too."""
    n = network(np.tile([30.0, 45.0], 12), p_nom=100.0)
    flow = solve(n, fixed_sizes="nameplate", **strategy)
    assert np.allclose(flow, np.tile([30.0, 45.0], 12))


def test_the_reliability_import_never_exceeds_the_schedule():
    """The sampled import unit of a sized link: a 100 MW size and a 30 MW schedule give at most 30 MW an hour."""
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy import eh_stages as ST

    n = network(np.repeat([30.0, 200.0], 12), p_nom_min=100.0)
    n.buses["carrier"] = "AC"
    (
        n.links["outage_rate_value"],
        n.links["outage_rate_basis"],
        n.links["mttr_hours"],
    ) = 0.02, "FOR", 24.0
    solve(n)
    assert n.links.at[LINK, "p_nom_opt"] == pytest.approx(100.0)
    scope = ST.hub_fleet_scope(n, default_strong_grid_pack().import_overlay)
    [unit] = [u for u in scope.import_units if u.name == f"link:{LINK}"]
    assert np.allclose(unit.capacity_series, np.repeat([30.0, 100.0], 12))


def test_the_binary_check_of_a_plan_holds_the_schedule_of_a_sized_link(monkeypatch):
    """The check fixes every size on a copy, where the schedule is in neither p_max_pu nor a size."""
    from services.solver import process_uc

    n = network(p_nom_min=100.0)
    solve(n)
    m = process_uc.window_copy(n, None, 0)
    assert not m.links.at[LINK, "p_nom_extendable"] and m.links.at[
        LINK, "p_nom"
    ] == pytest.approx(100.0)
    status, _, _ = process_uc._solve_window(
        m, m.snapshots[:12], False, SolverConfig(), {}, {}
    )
    assert status == "ok" and m.links_t.p0[LINK].iloc[:12].max() == pytest.approx(30.0)


def _survival_peak(n, monkeypatch):
    from services.adequacy import island_survival as S
    from services.solver import island as I

    peaks = []

    def solve_copy(c, extra, **kw):
        kw["multi_investment_periods"] = isinstance(c.snapshots, pd.MultiIndex)
        out = c.optimize(solver_name="highs", extra_functionality=extra, **kw)
        peaks.append(float(c.links_t.p0[LINK].max()))
        return out

    monkeypatch.setattr(
        I, "island_extra_functionality", lambda island, check=False: None
    )
    S.survival(
        n,
        {
            "requirements": {"scenarios": [], "values": {"sustained_h": 4.0}},
            "scenarios": [],
        },
        solve=solve_copy,
    )
    return peaks


def test_the_island_check_of_a_plan_holds_the_schedule(monkeypatch):
    n = network(p_nom_min=100.0)
    solve(n)
    assert _survival_peak(n, monkeypatch) == [pytest.approx(30.0)]


def test_the_island_check_holds_the_schedule_of_a_link_built_in_steps(monkeypatch):
    """After the solve the steps are one link again, with its bounds per period still stored."""
    n = network(periods=[2030, 2040], lifetime=50.0, build_year=2030)
    n.meta["vintage_bounds"] = {
        "Link": {
            LINK: {
                "2030": {"p_nom_min": 60.0, "p_nom_max": 60.0},
                "2040": {"p_nom_min": 20.0, "p_nom_max": 20.0},
            }
        }
    }
    solve(n, multi_investment_periods=True)
    assert n.links.at[LINK, "p_nom_opt"] > 30.0
    assert _survival_peak(n, monkeypatch) == [pytest.approx(30.0)]


#: Every function of the app that calls PyPSA's solve, with how often, and how a connection schedule reaches it. A new
#: one belongs here, with a test above: ``energization.apply_energization`` for a fixed link and
#: ``energization.wrap_lp`` for a sized one.
SOLVES = {
    (
        "services/solver_service.py",
        "run_simulation",
    ): 4,  # build_lp_chain: SCLOPF, rolling; a power flow; and held_reserves.solve around the full solve
    (
        "services/solver_service.py",
        "_optimize",
    ): 1,  # build_lp_chain: the full solve, including each real-start or relaxed attempt
    (
        "services/solver_service.py",
        "_held_or_not",
    ): 1,  # holds or releases reserves around that same full solve
    (
        "services/solver/myopic.py",
        "_run_myopic_foresight",
    ): 2,  # the same extra_fn, per period and operational step
    (
        "services/solver/myopic.py",
        "secured_solve",
    ): 1,  # the same extra_fn, a period with its outages
    (
        "services/solver/myopic.py",
        "_solve_once",
    ): 1,  # the same extra_fn, a period once per round of sized rings
    (
        "services/solver/operational.py",
        "run_windows",
    ): 1,  # the same extra_fn, one call per window
    (
        "services/solver/operational_gap.py",
        "reference",
    ): 1,  # the same keywords as the windows
    (
        "services/solver/process_uc.py",
        "_solve_window",
    ): 1,  # wrap_lp on the window's copy
    ("services/solver/island.py", "_default_solve"): 1,  # wrap_lp in island_study
    ("services/adequacy/island_survival.py", "_solve"): 1,  # wrap_lp in survival
    (
        "services/adequacy/sizing_loop_runner.py",
        "solve",
    ): 1,  # build_lp_chain in _prepare
    (
        "services/adequacy/sizing_loop_runner.py",
        "solve_once",
    ): 1,  # same _prepare for the direct solve of a sizing round
    ("project_templates/_build.py", "_verify_feasible"): 1,  # wrap_lp in it
    (
        "services/solver/co2_cap.py",
        "unreachable",
    ): 1,  # the solved model again, its rows still in it
    ("services/ac_pf_service.py", "_flow_and_capture"): 1,  # a power flow
    # Under every solve above: linopy's own, whose model already holds the schedule's rows.
    ("services/solver/module_stages.py", "install"): 2,
    ("services/solver/module_stages.py", "solve"): 1,
    ("services/solver/real_starts.py", "_with_sizes"): 1,  # only the size bounds change
    (
        "services/solver/real_starts.py",
        "price_with_fixed_starts",
    ): 1,  # only whole variables are fixed
    (
        "services/solver/real_starts.py",
        "_assign",
    ): 3,  # solution, duals and post-processing; no new solve
    # The solve it is given: one of the calls above.
    ("services/solver/built_rings.py", "_run"): 1,
    ("services/solver/built_rings.py", "__init__"): 1,
    # Not a network's solve: the dispatch of one simulated outage, over a finished plan. ``product_system.read_system``
    # takes the schedule's capacity (``energization.capped_mw``) before any of them.
    ("services/adequacy/product_dispatch.py", "_in_steps"): 9,
    ("services/adequacy/product_dispatch.py", "_held_back"): 1,
    ("services/adequacy/product_dispatch.py", "_totals"): 3,
    ("services/adequacy/product_dispatch.py", "_bound"): 1,
    # Not a network's solve: numpy's, and the runner a fork's stage is given.
    ("services/adequacy/mc.py", "ctmc_stationary"): 1,
    ("services/adequacy/plant_chain.py", "stationary"): 1,
    ("services/study_chain/bundle_chain.py", "_run_planning"): 1,
}


def solve_sites(sources) -> dict:
    """``{(file, function): solve references}``, each in its innermost function ("" outside one)."""
    import ast

    from tests.test_link_port_frames import solve_refs

    names = {
        "optimize",
        "optimize_security_constrained",
        "optimize_with_rolling_horizon",
        "solve",
        "solve_model",
    }
    found = {}
    for rel, text in sources:
        tree = ast.parse(text)
        fns = [
            f
            for f in ast.walk(tree)
            if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        # By line: ``n.optimize.optimize_security_constrained`` is one solve.
        for line in {ref.lineno for ref in solve_refs(tree, names)}:
            holders = [f for f in fns if f.lineno <= line <= f.end_lineno]
            where = max(holders, key=lambda f: f.lineno).name if holders else ""
            found[rel, where] = found.get((rel, where), 0) + 1
    return found


def test_every_solve_call_of_the_app_is_listed():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    paths = [p.relative_to(root) for p in sorted(root.rglob("*.py"))]
    assert SOLVES == solve_sites(
        (p.as_posix(), (root / p).read_text(encoding="utf-8"))
        for p in paths
        if p.parts[0] != "tests" and "node_modules" not in p.parts
    )


def test_the_list_sees_an_aliased_solve_and_the_function_it_sits_in():
    planted = "def f(n):\n    def g():\n        opt = n.optimize\n        opt()\n    getattr(n, 'optimize')()\n"
    assert solve_sites([("x.py", planted)]) == {("x.py", "g"): 1, ("x.py", "f"): 1}
