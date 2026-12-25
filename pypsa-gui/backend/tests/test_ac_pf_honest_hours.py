# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The AC power flow's figures say what they cover (engine check E2-02, E2-03, E2-05).

Losses of the two-bus line are worked out here from the line's own equation, not read from the engine.
"""

from __future__ import annotations

import math
import pathlib
import queue
import sys

import numpy as np
import pandas as pd
import pypsa
import pytest

from routers.results import _result_df
from services import ac_pf_service
from services.ac_pf_service import _pick_ac_pf_slack_bus, run_ac_pf_stage
from services.results import solved_hours
from services.results.losses import compute_losses_summary
from services.solver import pf_parts, pf_seed
from services.solver_service import SolverConfig

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "project_templates"))
import eh_templates as T  # noqa: E402

from tests._year_base import build_for_solve  # noqa: E402


def _flow(n):
    return run_ac_pf_stage(n, SolverConfig(), queue.Queue())


def _solve(n):
    n.optimize(solver_name="highs")
    return _flow(n)


def _net(hours=1):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=hours, freq="h"))
    return n


def _two_buses(p_set, hours=1, p_nom=1000.0, r=6.0, x=40.0):
    n = _net(hours)
    n.add("Bus", ["a", "b"], v_nom=110.0)
    n.add("Generator", "g", bus="a", p_nom=p_nom, marginal_cost=1, control="Slack")
    n.add("Line", "l", bus0="a", bus1="b", r=r, x=x, s_nom=500)
    n.add("Load", "d", bus="b", p_set=p_set, q_set=20.0)
    return n


def _line_loss(p, q=20.0, r=6.0, x=40.0, v=110.0):
    """MW lost on a line that delivers p + jq to its far end, from the quadratic for the far end's voltage."""
    b = 2 * (r * p + x * q) - v**2
    v2 = (-b + math.sqrt(b**2 - 4 * (r**2 + x**2) * (p**2 + q**2))) / 2
    return r * (p**2 + q**2) / v2


def _losses(n, out, source="ac_pf"):
    def frame(n, table, attr, which):
        return _result_df(n, table, attr, which, state=out)

    return compute_losses_summary(
        n, source, True, result_df=frame, hours=solved_hours.summary(out, n.snapshots)
    )


# --- E2-02: hours without a solution --------------------------------------------------------


def test_every_hour_solved():
    n = _two_buses([60, 60, 60, 110], 4)
    s = _losses(n, _solve(n))
    want = 3 * _line_loss(60) + _line_loss(110)
    assert s["total_mwh"] == pytest.approx(want, rel=1e-4)
    assert s["loss_pct_of_demand"] == pytest.approx(100 * want / 290, rel=1e-4)
    assert s["hours"] == {"total": 4, "solved": 4, "left_out": []}
    assert s["validity"]["complete"] is True


@pytest.mark.parametrize("p", [120, 150])
def test_an_hour_without_a_solution_counts_in_neither_losses_nor_demand(p):
    """At 120 MW PyPSA leaves huge trial values, at 150 MW missing ones."""
    n = _two_buses([60, 60, 60, p], 4)
    s = _losses(n, _solve(n))
    assert s["total_mwh"] == pytest.approx(3 * _line_loss(60), rel=1e-4)
    assert s["peak_mw"] == pytest.approx(_line_loss(60), rel=1e-4)
    assert s["total_demand_mwh"] == pytest.approx(180)
    assert s["loss_pct_of_demand"] == pytest.approx(100 * _line_loss(60) / 60, rel=1e-4)
    assert s["by_branch"][0]["loss_mwh"] == pytest.approx(s["total_mwh"])
    assert s["hours"] == {
        "total": 4,
        "solved": 3,
        "left_out": [{"snapshot": "2030-01-01T03:00:00", "period": None}],
    }
    assert s["validity"]["complete"] is False


def test_no_hour_solved_gives_no_total():
    n = _two_buses([150, 150], 2)
    s = _losses(n, _solve(n))
    assert s["hours"]["solved"] == 0
    assert [
        s[k] for k in ("total_mwh", "peak_mw", "total_demand_mwh", "loss_pct_of_demand")
    ] == [None] * 4


@pytest.mark.parametrize(
    "record", [None, [], [{"ok": True}], [{"ok": None}] * 2, ["yes", 1]]
)
def test_a_convergence_record_that_does_not_say_solved_counts_nothing(record):
    n = _two_buses([60, 60], 2)
    out = _solve(n) | {"ac_pf_convergence_list": record}
    s = _losses(n, out)
    assert (s["hours"]["total"], s["hours"]["solved"], s["total_mwh"]) == (2, 0, None)


def test_the_named_hours_are_bounded_and_the_count_is_not():
    k = solved_hours.MAX_NAMED + 5
    n = _two_buses([60] * k, k)
    out = _solve(n)
    out["ac_pf_convergence_list"] = [
        r | {"ok": i == 0} for i, r in enumerate(out["ac_pf_convergence_list"])
    ]
    s = _losses(n, out)
    assert (
        s["hours"]["solved"] == 1
        and len(s["hours"]["left_out"]) == solved_hours.MAX_NAMED
    )


def test_the_optimisations_own_losses_have_no_such_hours():
    n = _two_buses([60, 150], 2)
    s = _losses(n, _solve(n), source="lopf")
    assert s["hours"] is None and s["total_demand_mwh"] == pytest.approx(210)


# --- E2-03: parts that PyPSA cannot solve as they are ----------------------------------------


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_h2_hub", "eh_microgrid"])
def test_the_flow_runs_on_the_templates(tid):
    n = build_for_solve(T, tid)
    n.set_snapshots(n.snapshots[:6])
    before = n.generators.dtypes.copy(), list(n.generators.index), list(n.buses.index)
    out = _solve(n)
    assert (out["ac_pf_converged_count"], out["ac_pf_total_snapshots"]) == (6, 6)
    assert (list(n.generators.index), list(n.buses.index)) == before[1:]
    # The flow's own controls stand beside the typed ones (E2-22); nothing else is added.
    pd.testing.assert_series_equal(
        n.generators.dtypes.drop("control_solved"), before[0]
    )
    assert not [
        c
        for t in out["ac_pf_results"].values()
        for c in t.columns
        if "stand-in" in str(c)
    ]


@pytest.mark.parametrize("extra", ["fed", "store", "alone"])
def test_a_bus_without_a_generator_leaves_the_ac_part_as_it_was(extra):
    plain = _two_buses(60)
    want = _solve(plain)["ac_pf_results"]
    n = _two_buses(60)
    n.add("Bus", "h2", carrier="H2")
    if extra != "alone":
        n.add("Link", "electrolyser", bus0="a", bus1="h2", p_nom=5, efficiency=0.7)
        n.add("Load", "offtake", bus="h2", p_set=2.1)
    if extra == "store":
        n.add("Store", "tank", bus="h2", e_nom=10)
    out = _solve(n)
    assert out["ac_pf_converged_count"] == 1
    got = out["ac_pf_results"]
    for table in ("lines_t.p0", "lines_t.p1", "lines_t.q0"):
        np.testing.assert_allclose(got[table]["l"], want[table]["l"], atol=1e-6)
    np.testing.assert_allclose(
        got["buses_t.v_mag_pu"]["b"], want["buses_t.v_mag_pu"]["b"], atol=1e-9
    )
    # A hydrogen bus is no part of the AC network, so it needs no notice.
    assert out["ac_pf_notes"]["without_generator"] == []
    assert out["ac_pf_notes"]["single_buses"] == []


def test_a_bus_that_only_a_link_reaches_is_named():
    n = _two_buses(60)
    n.add("Bus", "hospital", v_nom=20.0, carrier="AC")
    n.add("Link", "tie", bus0="a", bus1="hospital", p_nom=5)
    n.add("Load", "ward", bus="hospital", p_set=2.0)
    notes = _solve(n)["ac_pf_notes"]
    assert notes["single_buses"] == ["hospital"] and notes["without_generator"] == []


def test_the_change_of_the_balancing_generator_is_stated():
    """It supplies the losses, which the optimisation left out; a snapshot without a solution does not count."""
    (g,) = _solve(_two_buses([60, 80, 150], 3))["ac_pf_notes"]["balancing"]
    assert g == {"generator": "g", "max_mw": pytest.approx(_line_loss(80), rel=1e-4)}


def test_a_site_fed_only_by_a_link_is_balanced_where_the_link_arrives():
    n = _net()
    n.add("Bus", ["grid", "far", "site"], v_nom=110.0)
    n.add("Generator", "supply", bus="grid", p_nom=1000, marginal_cost=1)
    n.add("Link", "poc", bus0="grid", bus1="site", p_nom=500)
    n.add("Line", "l", bus0="far", bus1="site", r=6.0, x=40.0, s_nom=500)
    n.add("Load", "d", bus="far", p_set=60.0, q_set=20.0)
    out = _solve(n)
    assert out["ac_pf_converged_count"] == 1
    (part,) = out["ac_pf_notes"]["without_generator"]
    assert (part["bus"], part["buses"]) == ("site", 2)
    assert part["max_mw"] == pytest.approx(_line_loss(60), rel=1e-4)


def _fed_by_a_link(p_set):
    n = _net(len(p_set))
    n.add("Bus", ["grid", "far", "site"], v_nom=110.0)
    n.add("Generator", "supply", bus="grid", p_nom=1000, marginal_cost=1)
    n.add("Link", "poc", bus0="grid", bus1="site", p_nom=500)
    n.add("Line", "l", bus0="far", bus1="site", r=6.0, x=40.0, s_nom=500)
    n.add("Load", "d", bus="far", p_set=p_set, q_set=20.0)
    return n


def test_the_power_made_up_leaves_out_the_hours_without_a_solution():
    """PyPSA's last trial value of the third hour is 10^17 MW."""
    out = _solve(_fed_by_a_link([60, 60, 150]))
    assert out["ac_pf_converged_count"] == 2
    (part,) = out["ac_pf_notes"]["without_generator"]
    assert part == {
        "bus": "site",
        "buses": 2,
        "max_mw": pytest.approx(_line_loss(60), rel=1e-4),
    }
    out = _solve(_fed_by_a_link([150]))
    assert out["ac_pf_converged_count"] == 0
    (part,) = out["ac_pf_notes"]["without_generator"]
    assert part["max_mw"] is None


def test_the_flow_balances_a_part_where_the_links_deliver_most():
    n = _fed_by_a_link([60])
    n.add("Bus", "h2", carrier="H2")
    n.add("Generator", "h2 supply", bus="h2", p_nom=100, marginal_cost=0.1)
    n.add("Link", "fuel cell", bus0="h2", bus1="far", p_nom=2, efficiency=0.5)
    (part,) = _solve(n)["ac_pf_notes"]["without_generator"]
    assert part["bus"] == "site"  # 59 MW arrive here, 1 MW at "far"


def test_a_delivery_at_a_later_port_counts():
    n = _fed_by_a_link([60])
    n.links["bus2"], n.links["efficiency2"] = "", 0.0
    n.add("Bus", "waste", carrier="heat")
    n.add("Load", "heat", bus="waste", p_set=60.0)
    n.links.loc["poc", ["bus1", "bus2", "efficiency2"]] = ["waste", "site", 1.0]
    (part,) = _solve(n)["ac_pf_notes"]["without_generator"]
    assert part["bus"] == "site"


def test_two_equal_deliveries_balance_at_the_first_by_name():
    n = _fed_by_a_link([0])
    n.links.at["poc", "p_set"] = 0.0
    (part,) = _solve(n)["ac_pf_notes"]["without_generator"]
    assert part["bus"] == "far"


def test_one_part_of_lines_and_one_of_transformers():
    n = _two_buses(60)
    n.add("Bus", ["c", "d"], v_nom=110.0)
    n.add("Generator", "g2", bus="c", p_nom=50, marginal_cost=1)
    n.add("Transformer", "t", bus0="c", bus1="d", x=0.1, r=0.01, s_nom=50)
    n.add("Load", "d2", bus="d", p_set=20.0, q_set_source="user")  # so pf 1
    out = _solve(n)
    assert out["ac_pf_converged_count"] == 1
    frames = out["ac_pf_results"]
    assert frames["lines_t.p0"]["l"].iloc[0] == pytest.approx(
        60 + _line_loss(60), rel=1e-4
    )
    # r on the transformer's own 50 MVA base; |V| is within 1 % of 1.
    loss = (frames["transformers_t.p0"] + frames["transformers_t.p1"])["t"].iloc[0]
    assert loss == pytest.approx(0.01 / 50 * 20**2, rel=0.02)


def _off_and_deleted(n, cls, name):
    """What the flow gives with the part switched off, and with it deleted."""
    outs = []
    for how in ("off", "deleted"):
        net = n.copy()
        if how == "off":
            net.c[cls].static.loc[name, "active"] = False
        else:
            net.remove(cls, name)
        out = _solve(net)
        frames = {
            key: frame.drop(columns=name, errors="ignore").iloc[0].to_dict()
            for key, frame in out["ac_pf_results"].items()
            if key in ("generators_t.p", "lines_t.p0", "buses_t.v_mag_pu")
        }
        notes = out["ac_pf_notes"]
        outs.append(
            (
                out["ac_pf_converged_count"],
                {k: pytest.approx(v, abs=1e-6) for k, v in frames.items()},
                [(p["bus"], p["buses"]) for p in notes["without_generator"]],
                [
                    pytest.approx(p["max_mw"], abs=1e-6)
                    for p in notes["without_generator"]
                ],
                notes["single_buses"],
                out["ac_pf_slack_bus_used"],
            )
        )
    return outs


def _comparable(out):
    """Plain numbers on one side: two ``approx`` never compare equal."""
    count, frames, parts, power, alone, slack = out
    plain = {k: v.expected for k, v in frames.items()}
    return count, plain, parts, [p.expected for p in power], alone, slack


def test_a_link_fed_site_flows_alike_with_its_own_unit_off_or_deleted():
    n = _fed_by_a_link([60])
    n.add("Generator", "backup", bus="site", p_nom=50, marginal_cost=5)
    off, deleted = _off_and_deleted(n, "Generator", "backup")
    assert _comparable(off) == deleted
    assert off[0] == 1 and off[2] == [("site", 2)]


def test_a_site_fed_by_a_link_in_reverse_flows_alike_with_its_own_unit_off_or_deleted():
    n = _fed_by_a_link([60])
    n.links.loc["poc", ["bus0", "bus1", "p_min_pu"]] = ["site", "grid", -1.0]
    n.add("Generator", "backup", bus="site", p_nom=50, marginal_cost=5)
    off, deleted = _off_and_deleted(n, "Generator", "backup")
    assert _comparable(off) == deleted
    assert off[0] == 1 and off[2] == [("site", 2)]


@pytest.mark.parametrize("off", [True, False])
def test_the_slack_bus_shown_is_the_one_that_balanced_the_flow(off):
    """The site's own unit is at "far", first by name; the link arrives at "site"."""
    n = _fed_by_a_link([60])
    if off:
        n.add("Generator", "backup", bus="far", p_nom=50, active=False)
    n.optimize(solver_name="highs")
    config = SolverConfig()  # a bus without a unit in service can't be chosen
    assert _pick_ac_pf_slack_bus(n, config) == "far"
    out = run_ac_pf_stage(n, config, queue.Queue())
    assert out["ac_pf_slack_bus_used"] == "site"
    (part,) = out["ac_pf_notes"]["without_generator"]
    assert part["bus"] == "site"


@pytest.mark.parametrize("cls", ["StorageUnit", "Store"])
def test_a_storage_fed_part_flows_alike_with_its_own_unit_off_or_deleted(cls):
    n = _two_buses(60)
    n.add("Bus", ["x", "y"], v_nom=110.0)
    n.add("Line", "xy", bus0="x", bus1="y", r=1.0, x=10.0, s_nom=90)
    n.add("Load", "own", bus="y", p_set=50.0)
    n.add("Generator", "backup", bus="y", p_nom=90, marginal_cost=5)
    if cls == "Store":
        n.add("Store", "cell", bus="x", e_nom=900, e_initial=900)
    else:
        size = {"p_nom": 90, "max_hours": 10, "state_of_charge_initial": 900}
        n.add("StorageUnit", "cell", bus="x", **size)
    off, deleted = _off_and_deleted(n, "Generator", "backup")
    assert _comparable(off) == deleted
    assert off[0] == 1 and off[2] == [("x", 2)]


@pytest.mark.parametrize("off", ["Line", "Transformer"])
def test_a_part_flows_alike_with_a_branch_off_or_deleted(off):
    """Its only branch, and then one beside a branch of the other class."""
    n = _fed_by_a_link([60])
    n.add("Bus", ["x", "y"], v_nom=110.0)
    n.add("Generator", "own", bus="x", p_nom=9, marginal_cost=2)
    n.add("Load", "own", bus="x", p_set=3.0)
    size = {"Line": {"x": 1.0, "r": 0.1}, "Transformer": {"x": 0.1, "r": 0.01}}
    for cls in (off, "Transformer" if off == "Line" else "Line"):
        n.add(cls, "xy", bus0="x", bus1="y", s_nom=9, **size[cls])
        a, b = _off_and_deleted(n, off, "xy")
        assert a[0] == 1 and _comparable(a) == b


def test_an_off_slack_unit_beside_a_part_without_a_generator():
    n = _fed_by_a_link([60])
    n.add("Generator", "first", bus="grid", p_nom=500, control="Slack")
    off, deleted = _off_and_deleted(n, "Generator", "first")
    assert _comparable(off) == deleted
    assert off[0] == 1


def test_a_part_that_nothing_feeds_is_still_refused_when_its_unit_is_off():
    n = _two_buses(60)
    n.add("Bus", "alone", v_nom=110.0)
    n.add("Generator", "backup", bus="alone", p_nom=50, active=False)
    n.add("Load", "own", bus="alone", p_set=5.0)
    n.add("StorageUnit", "off", bus="alone", p_nom=50, active=False)
    n.generators.at["g", "control"] = "Slack"
    with pytest.raises(ValueError, match="'backup'.*switched off"):
        pf_parts.solve(n, pf_seed.run_pf)


# --- E2-05: load that the optimisation left unserved ------------------------------------------


def _short(load=20.0):
    n = _two_buses(load, p_nom=15.0, r=1.0, x=5.0)
    n.loads.at["d", "q_set"] = 4.0
    n.add(
        "Generator",
        "voll_slack_d",
        bus="b",
        p_nom=1e3,
        marginal_cost=1e4,
        carrier="load_shedding",
    )
    return n


def test_the_flow_carries_only_the_served_load():
    n = _short()
    entered = n.loads.copy()
    out = _solve(n)
    frames, notes = out["ac_pf_results"], out["ac_pf_notes"]
    loss = _line_loss(15.0, 3.0, 1.0, 5.0)
    assert frames["loads_t.p"]["d"].iloc[0] == pytest.approx(15)
    assert frames["loads_t.q"]["d"].iloc[0] == pytest.approx(3)
    assert frames["generators_t.p"]["g"].iloc[0] == pytest.approx(15 + loss, rel=1e-4)
    assert notes["unserved"] == {
        "hours": 1,
        "peak_mw": pytest.approx(5),
        "carried_mw": 0,
    }
    assert notes["no_balance"] == 0
    (over,) = notes["above_rating"]
    assert (over["generator"], over["hours"], over["limit_mw"]) == ("g", 1, 15)
    assert over["worst_mw"] == pytest.approx(15 + loss, rel=1e-4)
    # the network keeps the load as entered, and the optimisation's result
    pd.testing.assert_frame_equal(n.loads, entered)
    assert n.loads_t.p_set.empty and n.loads_t.q_set.empty
    assert n.loads_t.p["d"].iloc[0] == pytest.approx(20)
    assert _losses(n, out)["total_demand_mwh"] == pytest.approx(15)


def test_the_unserved_load_of_a_bus_is_shared_by_size():
    n = _short(12.0)
    n.add("Load", "e", bus="b", p_set=8.0)
    n.add("Load", "elsewhere", bus="a", p_set=0.0)
    frames = _solve(n)["ac_pf_results"]
    assert frames["loads_t.p"].iloc[0].to_dict() == pytest.approx(
        {"d": 9.0, "e": 6.0, "elsewhere": 0.0}
    )


def test_what_a_link_could_not_get_is_unserved_and_the_flow_still_carries_it():
    """A bus with 5 MW of load and a 30 MW electrolyser, and 15 MW to supply them."""
    n = _short(5.0)
    n.loads.at["d", "q_set"] = 0.0
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="b", bus1="h2", p_nom=30, efficiency=0.7)
    n.add("Load", "hydrogen", bus="h2", p_set=21.0)
    out = _solve(n)
    assert out["ac_pf_notes"]["unserved"] == {
        "hours": 1,
        "peak_mw": pytest.approx(20),
        "carried_mw": pytest.approx(15),
    }
    # The link keeps its 30 MW, and draws 9.86 Mvar at the assumed power factor 0.95: x = 5, r = 1 ohm at 110 kV.
    assert out["ac_pf_results"]["generators_t.p"]["g"].iloc[0] == pytest.approx(
        30 + _line_loss(30, 9.86, 1.0, 5.0), rel=1e-6
    )


def test_a_record_without_the_line_flows_keeps_the_load():
    n = _two_buses([60, 80], 2)
    n.optimize(solver_name="highs")
    for port in ("p0", "p1"):
        n.lines_t[port] = n.lines_t[port].iloc[:, :0]
    log = queue.Queue()
    out = run_ac_pf_stage(n, SolverConfig(), log)
    said = [str(x) for x in log.queue if "does not balance in 2 snapshots" in str(x)]
    assert len(said) == 1
    assert out["ac_pf_notes"]["unserved"] is None
    assert out["ac_pf_notes"]["no_balance"] == 2
    assert out["ac_pf_results"]["loads_t.p"]["d"].tolist() == pytest.approx([60, 80])


@pytest.mark.parametrize("losses", [False, True])
def test_a_served_load_is_left_alone(losses):
    n = _two_buses(60)
    n.optimize(solver_name="highs", transmission_losses=2 if losses else False)
    out = _flow(n)
    notes = out["ac_pf_notes"]
    assert notes["unserved"] is None and not notes["above_rating"]
    assert notes["no_balance"] == 0
    assert out["ac_pf_results"]["loads_t.p"]["d"].iloc[0] == pytest.approx(60)


def test_the_flow_carries_the_load_as_the_optimisation_scaled_it():
    n = _two_buses(60)
    n.loads.at["d", "p_set"] = 66.0
    n.optimize(solver_name="highs")
    n.loads.at["d", "p_set"] = 60.0  # the solve's scaling is undone before the flow
    frames = _flow(n)["ac_pf_results"]
    assert frames["loads_t.p"]["d"].iloc[0] == pytest.approx(66)
    assert frames["loads_t.q"]["d"].iloc[0] == pytest.approx(22)


def test_an_empty_cell_in_the_optimisations_record_counts_as_the_load_entered():
    n = _short()
    n.add("Load", "e", bus="a", p_set=7.0)
    n.optimize(solver_name="highs")
    n.loads_t.p["e"] = np.nan
    frames = _flow(n)["ac_pf_results"]
    assert frames["loads_t.p"].iloc[0].to_dict() == pytest.approx({"d": 8.0, "e": 7.0})


def test_an_hour_without_a_solution_is_not_judged_against_the_rating():
    n = _two_buses([60, 150], 2)
    n.generators.at["g", "p_nom"] = 151.0
    assert _solve(n)["ac_pf_notes"]["above_rating"] == []


def test_a_load_that_is_off_is_neither_unserved_nor_carried():
    """The optimisation's record has a value for it too."""
    n = _two_buses(60)
    n.add("Load", "off", bus="b", p_set=25.0, active=False)
    out = _solve(n)
    assert n.loads_t.p["off"].iloc[0] == 25.0
    assert out["ac_pf_notes"]["unserved"] is None
    frames = out["ac_pf_results"]
    assert frames["loads_t.p"]["d"].iloc[0] == pytest.approx(60)
    assert frames["generators_t.p"]["g"].iloc[0] == pytest.approx(
        60 + _line_loss(60), rel=1e-4
    )


def test_a_load_that_is_off_takes_no_share_of_what_is_short():
    n = _short()
    n.add("Load", "off", bus="b", p_set=25.0, active=False)
    out = _solve(n)
    assert out["ac_pf_results"]["loads_t.p"]["d"].iloc[0] == pytest.approx(15)
    assert out["ac_pf_notes"]["unserved"] == {
        "hours": 1,
        "peak_mw": pytest.approx(5),
        "carried_mw": 0,
    }


def test_a_bus_behind_a_transformer_is_short_of_what_the_optimisation_left():
    n = _short()
    n.add("Bus", "c", v_nom=20.0)
    n.add("Transformer", "t", bus0="b", bus1="c", x=0.1, r=0.01, s_nom=50)
    n.loads.at["d", "bus"] = n.generators.at["voll_slack_d", "bus"] = "c"
    out = _solve(n)
    assert out["ac_pf_results"]["loads_t.p"]["d"].iloc[0] == pytest.approx(15)
    assert out["ac_pf_notes"]["unserved"]["peak_mw"] == pytest.approx(5)
    assert out["ac_pf_notes"]["no_balance"] == 0


def test_a_link_that_is_off_delivers_nothing_to_the_balancing_bus():
    n = _fed_by_a_link([60])
    n.add("Link", "off", bus0="grid", bus1="far", p_nom=500, active=False)
    n.links_t.p_set = pd.DataFrame({"poc": 60.0, "off": 400.0}, index=n.snapshots)
    n.links.at["poc", "efficiency"] = 0.9
    delivered = pf_parts._delivered(n)
    assert delivered.to_dict() == pytest.approx({"grid": 0, "far": 0, "site": 54})


def test_a_generator_that_the_optimisation_put_above_its_rating_is_not_named():
    n = _two_buses(60)
    n.optimize(solver_name="highs")
    n.generators.at["g", "p_nom"] = 50.0
    lp = n.generators_t.p.copy()
    assert ac_pf_service._above_rating(n, lp, [True]) == []
    (over,) = ac_pf_service._above_rating(n, lp - 1.0, [True])
    assert (over["generator"], over["worst_mw"], over["limit_mw"]) == ("g", 60.0, 50.0)
