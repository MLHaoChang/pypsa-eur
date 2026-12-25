"""The slack bus chosen in the solver settings is the one the AC power flow uses."""

import queue
import threading

import pypsa
import pytest

from services import ac_pf_service
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import _check_stage2_ac_pf


def _net(control="PQ") -> pypsa.Network:
    """Two islands: a-b (a cheap unit on a, two dear ones on b, the load on b) and c."""
    n = pypsa.Network()
    n.add("Bus", ["a", "b", "mid", "c"], v_nom=110.0)
    n.add("Generator", "ga", bus="a", p_nom=100.0, marginal_cost=1.0, control=control)
    n.add("Generator", "small", bus="b", p_nom=10.0, marginal_cost=5.0, control=control)
    n.add(
        "Generator", "large", bus="b", p_nom=200.0, marginal_cost=5.0, control=control
    )
    n.add("Generator", "gc", bus="c", p_nom=100.0, marginal_cost=1.0, control=control)
    n.add("Load", "load", bus="b", p_set=50.0, q_set=20.0)
    n.add("Load", "far", bus="c", p_set=5.0)
    n.add("Line", "am", bus0="a", bus1="mid", x=10.0, r=1.0, s_nom=100.0)
    n.add("Line", "mb", bus0="mid", bus1="b", x=10.0, r=1.0, s_nom=100.0)
    return n


def _run(n, bus):
    state, log = {}, queue.SimpleQueue()
    status = run_simulation(
        SolverConfig(run_ac_pf_after_lopf=True, ac_pf_slack_bus=bus),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **kw: state.update(kw),
    )
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return status, state, lines


def _flow(n, bus):
    status, state, lines = _run(n, bus)
    assert tuple(status) == ("ok", "lopf+ac_pf_ok"), lines[-3:]
    tables = state["ac_pf_results"]
    return (
        state["ac_pf_slack_bus_used"],
        tables["buses_t.v_mag_pu"].iloc[0],
        tables["generators_t.p"].iloc[0],
    )


def test_the_chosen_bus_balances_the_flow_and_holds_its_voltage():
    used, volts, power = _flow(_net(), "b")
    assert used == "b"
    assert volts["b"] == pytest.approx(1.0)
    # The solve gives ga 50 MW; the losses come from the slack, its largest unit.
    assert power["ga"] == pytest.approx(50.0)
    assert 0.0 < power["large"] < 1.0 and power["small"] == pytest.approx(0.0)


def _slack_buses(n) -> list[str]:
    """The slack bus of every island as the last flow found it, beside the typed controls (E2-22)."""
    return n.buses.index[n.buses["control_solved"] == "Slack"].tolist()


def test_the_former_slack_keeps_its_own_control_in_every_run():
    """A solve marks an island's first generator Slack; what was typed is put back, so a second run is like the first."""
    n = _net()
    for _ in range(2):
        _, state, lines = _run(n, "b")
        assert state["ac_pf_results"]["buses_t.v_mag_pu"].iloc[0]["a"] > 1.004
        assert not [line for line in lines if "was the slack" in line]
        assert n.generators.control["ga"] == "PQ"
        assert _slack_buses(n) == ["b", "c"]


@pytest.mark.parametrize("control", ["PV", "Slack"])
def test_a_former_slack_that_held_its_voltage_goes_on_holding_it(control):
    n = _net()
    n.generators.loc["ga", "control"] = control
    _, state, lines = _run(n, "b")
    assert state["ac_pf_results"]["buses_t.v_mag_pu"].iloc[0]["a"] == pytest.approx(1.0)
    said = "Generator 'ga' was the slack; it now holds its bus at 1 pu"
    assert [line for line in lines if said in line]


@pytest.mark.parametrize("bus", ["", "a"])
def test_no_choice_or_the_same_bus_gives_the_flow_as_before(bus):
    used, volts, power = _flow(_net(), bus)
    assert used == "a" and volts["b"] < 0.99
    assert power["ga"] > 50.0 and power["large"] == pytest.approx(0.0)


def test_a_marked_generator_on_the_chosen_bus_is_kept():
    n = _net()
    n.generators.loc["small", "control"] = "Slack"
    _, _, power = _flow(n, "b")
    assert 0.0 < power["small"] < 1.0 and power["large"] == pytest.approx(0.0)


def test_the_choice_leaves_other_islands_and_the_model_alone():
    n = _net()
    n.generators.loc["gc", "control"] = "Slack"
    _run(n, "")
    before = n.generators.control.copy()
    _flow(n, "b")
    assert _slack_buses(n) == ["b", "c"]
    assert n.generators.control.to_dict() == before.to_dict()


def test_a_part_that_only_a_link_feeds_is_balanced_as_without_the_choice():
    """The choice moves the slack of its own part; a part without a generator is balanced at its own bus."""

    def fed():
        n = _net()
        n.add("Bus", ["d", "e"], v_nom=110.0)
        n.add("Link", "tie", bus0="b", bus1="d", p_nom=20.0)
        n.add("Line", "de", bus0="d", bus1="e", x=10.0, r=1.0, s_nom=100.0)
        n.add("Load", "site", bus="e", p_set=10.0, q_set=2.0)
        return n

    slack, volts = {}, {}
    for bus in ("", "b"):
        n = fed()
        _, volts[bus], _ = _flow(n, bus)
        slack[bus] = _slack_buses(n)
    assert slack == {"": ["a", "c", "d"], "b": ["b", "c", "d"]}
    assert volts["b"][["d", "e"]].to_dict() == volts[""][["d", "e"]].to_dict()
    assert volts["b"]["e"] < 1.0


def test_a_part_keeps_the_slack_marked_in_it():
    n = _net()
    n.add(
        "Generator", "gc2", bus="mid2", p_nom=10.0, marginal_cost=9.0, control="Slack"
    )
    n.add("Bus", "mid2", v_nom=110.0)
    n.add("Line", "cm", bus0="c", bus1="mid2", x=10.0, r=1.0, s_nom=100.0)
    n.generators.loc["ga", "control"] = "Slack"
    _flow(n, "b")
    assert _slack_buses(n) == ["b", "mid2"]


def test_a_bus_that_is_gone_is_said_and_ignored():
    n = _net()
    _, state, lines = _run(n, "gone")
    assert state["ac_pf_slack_bus_used"] == "a"
    said = "Stage 2: The chosen slack bus"
    assert [
        line
        for line in lines
        if said in line and "“gone” is not in the network" in line
    ]
    for fine in ("", "b"):
        assert not [line for line in _run(n, fine)[2] if said in line]
    cfg = SolverConfig(run_ac_pf_after_lopf=True, ac_pf_slack_bus="gone")
    issues = [
        i for i in _check_stage2_ac_pf(n, cfg) if i.code == "stage2_slack_bus_gone"
    ]
    assert [i.severity for i in issues] == ["warning"]


@pytest.mark.parametrize("switched_off", [False, True])
def test_a_bus_without_a_generator_in_service_is_refused(switched_off):
    n = _net()
    if switched_off:
        n.add("Generator", "off", bus="mid", p_nom=9.0, active=False)
    cfg = SolverConfig(run_ac_pf_after_lopf=True, ac_pf_slack_bus="mid")
    issues = [
        i
        for i in _check_stage2_ac_pf(n, cfg)
        if i.code == "stage2_slack_bus_no_generator"
    ]
    assert [(i.severity, i.name) for i in issues] == [("error", "mid")]
    assert "no generator in service" in issues[0].message

    solved = run_simulation(
        SolverConfig(),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert solved[0] == "ok"
    before = n.generators.control.copy(), n.generators_t.p_set.copy()
    with pytest.raises(ValueError, match="no generator in service"):
        ac_pf_service.run_ac_pf_stage(n, cfg, queue.Queue())
    assert n.generators.control.equals(before[0]) and n.generators_t.p_set.equals(
        before[1]
    )


def test_the_automatic_pick_counts_only_units_that_are_on():
    """A large unit that is off on another island must not name that island's bus."""
    n = _net()
    n.add("Generator", "off", bus="c", p_nom=9000.0, active=False)
    n.buses["control"] = "PQ"
    assert ac_pf_service._pick_ac_pf_slack_bus(n, SolverConfig()) == "b"


@pytest.mark.parametrize("feeder", ["link", "storage"])
def test_a_bus_that_only_a_link_or_a_storage_feeds_is_refused(feeder):
    n = _net()
    n.add("Bus", "site", v_nom=110.0)
    n.add("Load", "l", bus="site", p_set=1.0)
    if feeder == "link":
        n.add("Link", "feed", bus0="a", bus1="site", p_nom=10.0)
    else:
        n.add(
            "StorageUnit", "feed", bus="site", p_nom=10.0, state_of_charge_initial=10.0
        )
    status, _, lines = _run(n, "site")
    assert status[1] == "validation_failed"
    assert any(
        "a link or a storage unit cannot balance the flow" in line for line in lines
    )


def test_a_plain_solve_ignores_the_setting():
    status = run_simulation(
        SolverConfig(ac_pf_slack_bus="mid"),
        _net(),
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert tuple(status) == ("ok", "optimal")


def test_the_order_of_the_units_on_the_bus_does_not_change_the_flow():
    n = _net()
    n.add("Generator", "twin", bus="b", p_nom=200.0, marginal_cost=5.0)
    turned = n.copy()
    turned.c.generators.static = turned.generators.loc[
        ["ga", "twin", "large", "small", "gc"]
    ]
    (_, volts, power), (_, volts_turned, power_turned) = (
        _flow(n, "b"),
        _flow(turned, "b"),
    )
    assert volts_turned[volts.index].to_dict() == pytest.approx(volts.to_dict())
    on_b = ["small", "large", "twin"]
    assert power_turned[on_b].sum() == pytest.approx(power[on_b].sum())


def test_the_controls_are_as_before_when_the_flow_fails(monkeypatch):
    from services.solver import pf_seed

    n = _net()
    assert _run(n, "")[0][0] == "ok"
    before = n.generators.control.copy()

    def fails(network, *_, **__):
        assert network.generators.at["large", "control"] == "Slack"
        raise RuntimeError("no flow")

    monkeypatch.setattr(pf_seed, "run_pf", fails)
    with pytest.raises(RuntimeError, match="no flow"):
        ac_pf_service.run_ac_pf_stage(
            n, SolverConfig(ac_pf_slack_bus="b"), queue.Queue()
        )
    assert n.generators.control.equals(before)
