# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The AC power flow of a project built in stages (issue 43, STAGED-AC-1): one flow per investment period, with
only the assets that stand in it. Each period is checked against hand figures or against a one-period project
that holds only its assets."""

from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver_service import SolverConfig, run_simulation

PERIODS = [2030, 2040]


def _staged(periods=PERIODS, hours=1) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    n.set_investment_periods(periods)
    n.add("Carrier", "AC")
    return n


def two_lines(old_lifetime=40.0, periods=PERIODS) -> pypsa.Network:
    """33 kV, a 40 MW load over one line, a second one built in 2040; each r 0.1 and x 1.0 ohm."""
    n = _staged(periods)
    n.add("Bus", ["a", "b"], v_nom=33.0, carrier="AC", control=["Slack", "PQ"])
    n.add(
        "Generator",
        "g",
        bus="a",
        p_nom=100.0,
        marginal_cost=1.0,
        control="Slack",
        build_year=2025,
        lifetime=40,
    )
    n.add("Load", "l", bus="b", p_set=40.0, q_set=0.0)
    for name, year, life in (("old", 2030, old_lifetime), ("new", 2040, 40.0)):
        n.add(
            "Line",
            name,
            bus0="a",
            bus1="b",
            r=0.1,
            x=1.0,
            s_nom=60.0,
            build_year=year,
            lifetime=life,
        )
    return n


def run(n, **config):
    """A run of the power flow alone, and its log."""
    log = queue.SimpleQueue()
    config = {"mode": "pf", "multi_investment_periods": True} | config
    status = run_simulation(
        SolverConfig(**config),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **_: None,
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return tuple(status), "\n".join(lines)


def at(table: pd.DataFrame, period: int) -> pd.Series:
    return table.loc[period].iloc[0]


def test_each_period_has_only_the_lines_that_stand():
    n = two_lines()
    status, _ = run(n)
    assert status == ("ok", "ok")
    p0, volts = n.lines_t.p0, n.buses_t.v_mag_pu
    # One line: losses r P² / V² = 0.1 x 40² / 33² = 0.147 MW, the rest is the voltage drop.
    assert at(p0, 2030)["old"] == pytest.approx(40.148, abs=1e-3)
    assert at(p0, 2030)["new"] == 0.0
    assert at(volts, 2030)["b"] == pytest.approx(0.9956, abs=5e-5)
    assert at(p0, 2040).tolist() == pytest.approx([20.037, 20.037], abs=1e-3)
    assert at(volts, 2040)["b"] == pytest.approx(0.9980, abs=5e-5)


def test_a_line_whose_life_ends_is_out_of_the_later_period():
    n = two_lines(old_lifetime=10.0)
    assert run(n)[0] == ("ok", "ok")
    p0 = n.lines_t.p0
    assert at(p0, 2030).tolist() == pytest.approx([40.148, 0.0], abs=1e-3)
    assert at(p0, 2040).tolist() == pytest.approx([0.0, 40.148], abs=1e-3)


def inputs(n) -> dict:
    """Every input of ``n``, static and by snapshot."""
    out = {}
    for c in n.components:
        d = c.defaults
        given = d.index[d["status"].astype(str).str.startswith("Input")]
        # PyPSA's flow fills a branch's blank carrier from its buses, on a flat project too.
        out[c.name, "static"] = c.static.reindex(
            columns=c.static.columns.intersection(given).drop(
                "carrier", errors="ignore"
            )
        ).copy()
        for attr, table in c.dynamic.items():
            if attr in given and not table.empty:
                out[c.name, attr] = table.copy()
    return out


def assert_same_inputs(before: dict, after: dict) -> None:
    assert before.keys() == after.keys()
    for key, table in before.items():
        pd.testing.assert_frame_equal(table, after[key], obj=str(key))


def test_a_flow_leaves_the_inputs_as_they_were():
    n = two_lines()
    before = inputs(n)
    run(n)
    assert_same_inputs(before, inputs(n))


def test_a_flow_that_raises_leaves_the_inputs_as_they_were(monkeypatch):
    n = two_lines()
    before = inputs(n)
    calls = []
    real = pypsa.Network.pf

    def second_one_raises(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("stop in the second period")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pypsa.Network, "pf", second_one_raises)
    status, log = run(n)
    assert status[0] == "error"
    assert "stop in the second period" in log
    assert_same_inputs(before, inputs(n))
    assert n.lines_t.p0.empty or not np.any(n.lines_t.p0.to_numpy())


def solved(n, **config):
    """A solve with the AC power flow after it: status, log, and the run's state."""
    log, state = queue.SimpleQueue(), {}
    config = {"run_ac_pf_after_lopf": True, "multi_investment_periods": True} | config
    status = run_simulation(
        SolverConfig(**config),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **kw: state.update(kw),
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return tuple(status), "\n".join(lines), state


def only(build, period: int) -> pypsa.Network:
    """The one-period project that holds only what ``build`` has standing in ``period``."""
    n = build([period])
    for component in ("Generator", "Line", "Link", "Transformer", "StorageUnit"):
        static = n.c[component].static
        if not static.empty:
            stands = (static["build_year"] <= period) & (
                period < static["build_year"] + static["lifetime"]
            )
            n.remove(component, static.index[~stands])
    return n


def test_the_flow_after_a_solve_has_only_the_lines_that_stand():
    n = two_lines()
    status, log, state = solved(n)
    assert status[0] == "ok", log
    assert [row["ok"] for row in state["ac_pf_convergence_list"]] == [True, True]
    for period in PERIODS:
        status, log, alone = solved(only(lambda p: two_lines(periods=p), period))
        assert status[0] == "ok", log
        for key in (
            "lines_t.p0",
            "lines_t.q0",
            "buses_t.v_mag_pu",
            "generators_t.p",
            "generators_t.q",
        ):
            expected = alone["ac_pf_results"][key].loc[period]
            table = state["ac_pf_results"][key].loc[period]
            pd.testing.assert_frame_equal(
                table[expected.columns], expected, check_names=False, rtol=0, atol=1e-6
            )
    assert at(state["ac_pf_results"]["lines_t.p0"], 2030)["new"] == 0.0
    periods = state["ac_pf_notes"]["periods"]
    assert [(one["period"], one["refused"]) for one in periods] == [
        (2030, None),
        (2040, None),
    ]
    assert [(s["bus"], s["generator"]) for one in periods for s in one["slacks"]] == [
        ("a", "g"),
        ("a", "g"),
    ]
    # Loads without a stated reactive demand get the default for their kind in every period (LOAD-PF-2), so the
    # losses are above the 0.148 and 0.074 MW of the flow alone.
    assert [one["slacks"][0]["max_mw"] for one in periods] == pytest.approx(
        [0.1684, 0.0827], abs=1e-4
    )


def test_the_slack_that_is_retired_is_taken_over_and_named():
    n = two_lines()
    n.generators.loc["g", "lifetime"] = 10.0  # stands 2025 to 2034
    n.add(
        "Generator",
        "h",
        bus="b",
        p_nom=100.0,
        marginal_cost=5.0,
        build_year=2025,
        lifetime=40,
    )
    status, log, state = solved(n)
    assert status[0] == "ok", log
    periods = state["ac_pf_notes"]["periods"]
    assert [[(s["bus"], s["generator"]) for s in one["slacks"]] for one in periods] == [
        [("a", "g")],
        [("b", "h")],
    ]
    assert state["ac_pf_slack_bus_used"] == "a (2030), b (2040)"


def test_a_chosen_slack_bus_without_a_unit_in_one_period_is_chosen_again_there():
    n = two_lines()
    n.add(
        "Generator",
        "h",
        bus="b",
        p_nom=10.0,
        marginal_cost=500.0,
        build_year=2040,
        lifetime=40,
    )
    status, log, state = solved(n, ac_pf_slack_bus="b")
    assert status[0] == "ok", log
    assert "has no generator in service in investment period 2030" in log
    periods = state["ac_pf_notes"]["periods"]
    assert [one["slacks"][0]["bus"] for one in periods] == ["a", "b"]


def site_fed_by_a_link() -> pypsa.Network:
    """A site behind a link that is built in 2040; its load is there in both periods."""
    n = two_lines()
    n.add("Bus", "site", v_nom=33.0, carrier="AC")
    n.add(
        "Link",
        "feed",
        bus0="b",
        bus1="site",
        p_nom=10.0,
        p_set=5.0,
        build_year=2040,
        lifetime=40,
    )
    n.add("Load", "site load", bus="site", p_set=5.0, q_set=0.0)
    return n


def test_a_period_with_a_part_that_nothing_feeds_is_refused_and_the_others_solve():
    n = site_fed_by_a_link()
    status, log = run(n)
    assert status == ("ok", "ok"), log
    assert "investment period 2030 not calculated" in log
    assert "“site” needs up to 5 MW" in log
    assert n.lines_t.p0.loc[2030].isna().all().all()
    assert n.buses_t.v_mag_pu.loc[2030].isna().all().all()
    assert at(n.buses_t.v_mag_pu, 2040).notna().all()


def test_a_run_with_every_period_refused_fails():
    n = site_fed_by_a_link()
    n.links.loc["feed", "build_year"] = 2050
    status, log = run(n)
    assert status[0] == "error"
    assert "Investment period 2030" in log and "Investment period 2040" in log
    assert n.lines_t.p0.empty


def test_a_period_that_does_not_converge_leaves_the_other():
    n = two_lines()
    n.loads_t.p_set = pd.DataFrame({"l": [40.0, 4000.0]}, index=n.snapshots)
    status, log = run(n)
    assert status == ("ok", "ok"), log
    assert at(n.lines_t.p0, 2030)["old"] == pytest.approx(40.148, abs=1e-3)
    # the hour of 4000 MW is the one of 2040
    assert "investment period 2040: 1 of 1 snapshot(s) did not converge" in log
    assert "investment period 2030: 1 of 1" not in log
    # nothing converged in 2040: no generator is said to have given anything there
    assert "investment period 2030: generator" in log
    assert "investment period 2040: generator" not in log


def test_a_bus_on_which_nothing_stands_has_no_voltage_in_that_period():
    n = two_lines()
    n.add("Bus", "c", v_nom=33.0)
    n.add(
        "Line",
        "later",
        bus0="b",
        bus1="c",
        r=0.1,
        x=1.0,
        s_nom=60,
        build_year=2040,
        lifetime=40,
    )
    assert run(n)[0] == ("ok", "ok")
    volts = n.buses_t.v_mag_pu
    assert np.isnan(at(volts, 2030)["c"])
    assert at(volts, 2040)["c"] == pytest.approx(at(volts, 2040)["b"])
    assert at(n.lines_t.p0, 2030)["later"] == 0.0


def test_a_part_that_only_a_link_draws_from_is_refused_with_what_it_draws():
    n = two_lines()
    n.add("Bus", "site", v_nom=33.0)
    n.add("Link", "export", bus0="site", bus1="b", p_nom=10, p_set=5.0)
    status, log = run(n)
    assert status[0] == "error", log
    assert "“site” needs up to 5 MW" in log


def ring(periods) -> pypsa.Network:
    """110 kV ring of three buses with a phase-shifting transformer to a second island (c2 - d), which a line that is
    built in 2040 joins to the ring. One ring line comes in 2040 too."""
    n = _staged(periods)
    n.add("Bus", ["a", "b", "c", "d", "e"], v_nom=110.0, carrier="AC")
    n.buses.loc["a", "control"] = "Slack"
    n.add(
        "Generator",
        "g",
        bus="a",
        p_nom=200.0,
        control="Slack",
        build_year=2025,
        lifetime=40,
    )
    n.add(
        "Generator",
        "h",
        bus="d",
        p_nom=100.0,
        control="Slack",
        p_set=10.0,
        build_year=2025,
        lifetime=40,
    )
    n.add("Load", "lb", bus="b", p_set=30.0, q_set=8.0)
    n.add("Load", "lc", bus="c", p_set=20.0, q_set=5.0)
    n.add("Load", "le", bus="e", p_set=15.0, q_set=3.0)
    for name, a, b, year in (
        ("ab", "a", "b", 2030),
        ("bc", "b", "c", 2030),
        ("ca", "c", "a", 2040),
        ("de", "d", "e", 2030),
        ("join", "c", "d", 2040),
    ):
        n.add(
            "Line",
            name,
            bus0=a,
            bus1=b,
            r=1.0,
            x=8.0,
            s_nom=100.0,
            build_year=year,
            lifetime=40,
        )
    n.add(
        "Transformer",
        "shift",
        bus0="a",
        bus1="b",
        x=0.1,
        r=0.01,
        s_nom=100.0,
        phase_shift=5.0,
        build_year=2030,
        lifetime=40,
    )
    return n


def test_each_period_equals_a_project_that_has_only_its_parts():
    n = ring(PERIODS)
    assert run(n)[0] == ("ok", "ok")
    for period in PERIODS:
        one = ring([period])
        for component in ("Line", "Transformer"):
            static = one.c[component].static
            one.remove(component, static.index[static["build_year"] > period])
        assert run(one)[0] == ("ok", "ok")
        for component, attr in (
            ("buses", "v_mag_pu"),
            ("buses", "v_ang"),
            ("lines", "p0"),
            ("lines", "q0"),
            ("transformers", "p0"),
            ("generators", "p"),
            ("generators", "q"),
        ):
            alone = getattr(getattr(one, f"{component}_t"), attr).loc[period]
            table = getattr(getattr(n, f"{component}_t"), attr).loc[period]
            # a balancing unit without a setpoint has no MW in a flow without stages (PyPSA adds the balance to
            # an empty number); per period it has one, which the log names
            table = table.where(
                alone.reindex(columns=table.columns).notna()
                | ~table.columns.isin(alone.columns)
            )
            pd.testing.assert_frame_equal(
                table[alone.columns], alone, check_names=False, rtol=0, atol=1e-6
            )


def with_transformer(**size) -> pypsa.Network:
    n = two_lines()
    n.add("Bus", "c", v_nom=11.0, carrier="AC")
    n.add(
        "Transformer",
        "t",
        bus0="b",
        bus1="c",
        x=0.1,
        r=0.01,
        build_year=2030,
        lifetime=40,
        **size,
    )
    n.add("Load", "lc", bus="c", p_set=10.0, q_set=5.0)
    return n


@pytest.mark.parametrize("entered", [0.0, 50.0, 200.0])
def test_after_a_solve_a_branch_has_its_built_size(entered):
    n = with_transformer(
        s_nom=entered,
        s_nom_extendable=True,
        s_nom_min=200.0,
        s_nom_max=200.0,
        capital_cost=1.0,
    )
    status, log, state = solved(n)
    assert status[0] == "ok", log
    status, log, fixed = solved(with_transformer(s_nom=200.0))
    pd.testing.assert_frame_equal(
        state["ac_pf_results"]["buses_t.v_mag_pu"],
        fixed["ac_pf_results"]["buses_t.v_mag_pu"],
        rtol=0,
        atol=1e-6,
    )


def test_after_a_solve_a_built_line_without_a_size_is_named():
    """Nothing says to which size its impedance belongs, so the built size does not change it."""
    n = two_lines()
    columns = ["s_nom", "s_nom_extendable", "s_nom_min", "s_nom_max", "capital_cost"]
    n.lines.loc["new", columns] = [0.0, True, 50.0, 100.0, 1.0]
    status, log, _ = solved(n)
    assert status == ("ok", "lopf+ac_pf_ok"), log
    assert "“new” has no size today, so it keeps its entered impedance" in log


def test_an_island_keeps_its_slack_when_the_other_loses_its_own():
    n = two_lines()
    n.generators.loc["g", "lifetime"] = 10  # retired before 2040
    n.add(
        "Generator",
        "g2",
        bus="a",
        p_nom=100.0,
        marginal_cost=2.0,
        build_year=2035,
        lifetime=40,
    )
    n.add("Bus", ["c", "d"], v_nom=33.0, carrier="AC", control=["Slack", "PQ"])
    n.add(
        "Generator",
        "far",
        bus="c",
        p_nom=50.0,
        marginal_cost=1.0,
        control="Slack",
        build_year=2025,
        lifetime=40,
    )
    n.add("Load", "ld", bus="d", p_set=5.0)
    n.add(
        "Line",
        "cd",
        bus0="c",
        bus1="d",
        r=0.1,
        x=1.0,
        s_nom=20.0,
        build_year=2025,
        lifetime=40,
    )
    status, log, state = solved(n)
    assert status == ("ok", "lopf+ac_pf_ok"), log
    by_period = {
        row["period"]: [s["generator"] for s in row["slacks"]]
        for row in state["ac_pf_notes"]["periods"]
    }
    assert sorted(by_period[2030]) == ["far", "g"]
    assert sorted(by_period[2040]) == ["far", "g2"]


def test_an_unstated_reactive_demand_is_filled_in_every_period():
    n = two_lines()
    n.loads["q_set"] = 0.0
    status, log, state = solved(n)
    assert status == ("ok", "lopf+ac_pf_ok"), log
    q = state["ac_pf_results"]["buses_t.q"]["b"]
    # the load of 40 MW has no Mvar typed: the flow gives it some, in each period the same
    assert at(state["ac_pf_results"]["buses_t.q"], 2030)["b"] < -5
    assert q.loc[2030].iloc[0] == pytest.approx(q.loc[2040].iloc[0], abs=1e-6)


def test_each_period_names_what_balances_it_and_how_much():
    n = two_lines()
    n.generators.loc["g", "p_nom"] = 40.1  # 40.148 MW with one line, 40.074 MW with two
    status, log = run(n)
    assert status == ("ok", "ok"), log
    assert (
        "investment period 2030: generator “g” balances the flow at bus “a”, giving up to 40.15 MW"
        in log
    )
    assert (
        "That is more than its size of 40.1 MW."
        in log.split("investment period 2040")[0]
    )
    assert (
        "investment period 2040: generator “g” balances the flow at bus “a”, giving up to 40.07 MW"
        in log
    )


def test_a_flow_alone_refuses_a_transformer_of_size_zero_by_name():
    n = two_lines()
    n.add("Bus", "c", v_nom=11.0, carrier="AC")
    n.add(
        "Transformer",
        "t",
        bus0="b",
        bus1="c",
        x=0.1,
        s_nom=0.0,
        build_year=2040,
        lifetime=40,
    )
    status, log = run(n)
    assert status == ("ok", "ok"), log
    assert (
        "investment period 2040 not calculated. Transformer “t” has size 0: enter a size."
        in log
    )
    assert n.buses_t.v_mag_pu.loc[2040].isna().all().all()
    assert at(n.lines_t.p0, 2030)["old"] == pytest.approx(40.148, abs=1e-3)


def test_a_stop_in_a_later_period_leaves_no_half_result(monkeypatch):
    n = two_lines()
    before = inputs(n)
    calls = []
    real = pypsa.Network.pf

    def stop_at_the_second(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(self, *args, **kwargs)

    from services.solver import pf_stages

    monkeypatch.setattr(pypsa.Network, "pf", stop_at_the_second)
    with pytest.raises(KeyboardInterrupt):
        pf_stages.solve(
            n,
            lambda m, hours: (m.pf(hours), []),
            sized_by_solve=False,
            converged=lambda r, h: [True] * len(h),
        )
    n.remove(
        "SubNetwork", list(n.sub_networks.index)
    )  # the run paths do this (`typed_topology.put_back`)
    assert_same_inputs(before, inputs(n))
    assert n.lines_t.p0.empty and n.buses_t.v_mag_pu.empty
    assert pf_stages.counted_every_period(n)


def test_a_part_the_user_switched_off_stays_off():
    n = two_lines()
    n.lines.loc["new", "active"] = False
    assert run(n)[0] == ("ok", "ok")
    assert n.lines["active"].tolist() == [True, False]
    assert at(n.lines_t.p0, 2040).tolist() == pytest.approx([40.148, 0.0], abs=1e-3)


def test_a_single_period_in_which_a_part_does_not_stand_gets_the_flow_without_it():
    n = two_lines(periods=[2030])
    assert run(n)[0] == ("ok", "ok")
    assert n.lines_t.p0.iloc[0].tolist() == pytest.approx([40.148, 0.0], abs=1e-3)


def test_a_new_flow_is_kept_and_an_old_stored_one_is_not():
    from services.ac_pf_service import without_staged_flow

    n = two_lines()
    status, log, state = solved(n)
    assert status[0] == "ok", log
    assert without_staged_flow(n, dict(state), False) == {}
    del n.meta["ac_pf_by_period"]  # as a flow stored before this one ran per period
    assert without_staged_flow(n, dict(state), False)["ac_pf_results"] is None


def test_only_a_project_built_in_stages_is_calculated_per_period():
    from services.solver import pf_stages

    one = two_lines(periods=(2040,))
    assert pf_stages.periods(one) is None, "one period in which everything stands"
    flat = pypsa.Network()
    flat.set_snapshots(pd.date_range("2040-01-01", periods=1, freq="h"))
    assert pf_stages.periods(flat) is None
    assert [p for p, _ in pf_stages.periods(two_lines())] == [2030, 2040]


def flow_of(n):
    from services.solver import pf_stages

    return pf_stages.solve(
        n,
        lambda m, hours: (m.pf(hours), []),
        sized_by_solve=False,
        converged=lambda r, h: [True] * len(h),
    )


def test_what_a_link_delivers_in_another_period_does_not_feed_this_one():
    n = site_fed_by_a_link()
    n.links.loc["feed", "build_year"] = 2030
    n.links_t.p_set = pd.DataFrame({"feed": [0.0, 5.0]}, index=n.snapshots)
    flow = flow_of(n)
    assert flow.ok == [False, True]
    assert "“site” needs up to 5 MW" in flow.periods[0].refused


def test_a_part_that_gets_power_in_another_period_only_needs_no_stand_in_here():
    n = site_fed_by_a_link()
    n.links.loc["feed", "build_year"] = 2030
    n.links_t.p_set = pd.DataFrame({"feed": [0.0, 5.0]}, index=n.snapshots)
    n.loads_t.p_set = pd.DataFrame({"site load": [0.0, 5.0]}, index=n.snapshots)
    n.add("Generator", "later", bus="site", p_nom=10.0, build_year=2045, lifetime=40)
    first, second = flow_of(n).periods
    assert first.parts == []
    assert [part["bus"] for part in second.parts] == ["site"]


def test_the_slack_that_a_period_chose_is_not_left_on_the_project():
    n = two_lines()
    n.buses["control"] = "PQ"
    n.generators["control"] = "PQ"
    flow_of(n)
    assert n.generators["control"].tolist() == ["PQ"]
    assert n.buses["control"].tolist() == ["PQ", "PQ"]


def island_with_charging() -> pypsa.Network:
    """Beside the two lines, an island c - d whose generator retires before 2040. Its load is 0 in 2040, but the
    line's charging still needs Mvar."""
    n = two_lines()
    n.add("Bus", ["c", "d"], v_nom=33.0, carrier="AC")
    n.add(
        "Generator",
        "h",
        bus="c",
        p_nom=50.0,
        control="Slack",
        build_year=2025,
        lifetime=10,
    )
    n.add(
        "Line",
        "cd",
        bus0="c",
        bus1="d",
        r=0.1,
        x=1.0,
        b=2e-3,
        s_nom=60.0,
        build_year=2030,
        lifetime=40,
    )
    n.add("Load", "ld", bus="d", p_set=0.0, q_set=0.0)
    n.loads_t.p_set["ld"] = [5.0, 0.0]
    return n


def test_charging_on_a_part_whose_generator_has_retired_takes_only_that_period():
    n = island_with_charging()
    status, log = run(n)
    assert status == ("ok", "ok"), log
    assert "investment period 2040 not calculated" in log
    assert "Generator “h” and every other generator" in log and "not in service" in log
    assert "switched off" not in log
    assert np.isfinite(n.buses_t.v_mag_pu.loc[2030]).all(axis=None)
    assert n.lines_t.p0.loc[2030, "cd"].iloc[0] == pytest.approx(5.0, abs=0.05)
    assert n.buses_t.v_mag_pu.loc[2040].isna().all(axis=None)


def test_a_part_that_only_storage_feeds_is_not_refused():
    for kind, size in (("StorageUnit", {"p_nom": 50.0}), ("Store", {"e_nom": 50.0})):
        n = two_lines()
        n.add("Bus", ["c", "d"], v_nom=33.0, carrier="AC")
        n.add(kind, "s", bus="c", build_year=2030, lifetime=40, **size)
        n.add(
            "Line",
            "cd",
            bus0="c",
            bus1="d",
            r=0.1,
            x=1.0,
            s_nom=60.0,
            build_year=2030,
            lifetime=40,
        )
        n.add("Load", "ld", bus="d", p_set=5.0, q_set=0.0)
        status, log = run(n)
        assert status == ("ok", "ok"), log
        assert "not calculated" not in log, kind


def test_a_need_in_a_later_hour_of_the_period_counts():
    n = _staged(hours=2)
    n.add("Bus", ["a", "b", "c", "d"], v_nom=33.0, carrier="AC")
    n.buses.loc["a", "control"] = "Slack"
    n.add(
        "Generator",
        "g",
        bus="a",
        p_nom=100.0,
        control="Slack",
        build_year=2025,
        lifetime=40,
    )
    n.add(
        "Line",
        "ab",
        bus0="a",
        bus1="b",
        r=0.1,
        x=1.0,
        s_nom=60.0,
        build_year=2030,
        lifetime=40,
    )
    n.add(
        "Line",
        "cd",
        bus0="c",
        bus1="d",
        r=0.1,
        x=1.0,
        s_nom=60.0,
        build_year=2030,
        lifetime=40,
    )
    n.add("Load", "lb", bus="b", p_set=10.0, q_set=0.0)
    n.add("Load", "ld", bus="d", p_set=0.0, q_set=0.0)
    n.loads_t.p_set["ld"] = [
        0.0,
        7.0,
        0.0,
        0.0,
    ]  # only the second hour of 2030 needs power
    status, log = run(n)
    assert status == ("ok", "ok"), log
    assert "investment period 2030 not calculated" in log and "needs up to 7 MW" in log
    assert "investment period 2040 not calculated" not in log
