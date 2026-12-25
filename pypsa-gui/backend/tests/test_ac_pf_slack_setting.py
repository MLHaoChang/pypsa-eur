"""The slack bus chosen in the solver settings is the one the AC power flow uses."""

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services import ac_pf_service
from services.solver import own_controls
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import _check_stage2_ac_pf, validate_for_run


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


def test_two_runs_with_a_chosen_slack_bus_are_the_same():
    """The solve marks an island's first generator Slack. That is not the user's choice, and it does not stay."""
    n = _net()
    volts = []
    for _ in range(2):
        _, state, lines = _run(n, "b")
        volts.append(state["ac_pf_results"]["buses_t.v_mag_pu"].iloc[0].to_dict())
        assert not [line for line in lines if "was the slack" in line]
        assert set(n.generators.control) == {"PQ"}
    assert volts[0]["a"] > 1.004 and volts[1] == volts[0]


def test_a_slack_that_the_user_marked_holds_its_voltage_and_the_log_says_so():
    n = _net()
    n.generators.loc["ga", "control"] = "Slack"
    _, state, lines = _run(n, "b")
    assert state["ac_pf_results"]["buses_t.v_mag_pu"].iloc[0]["a"] == pytest.approx(1.0)
    said = "Generator 'ga' was the slack; it now holds its bus at 1 pu"
    assert [line for line in lines if said in line]
    assert n.generators.control["ga"] == "Slack"


OWN = {"ga": "PQ", "small": "PV", "large": "PV", "gc": "PQ"}


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"mode": "pf"},
        {"run_ac_pf_after_lopf": True},
        {"run_ac_pf_after_lopf": True, "ac_pf_slack_bus": "a"},
        {"solve_strategy": "rolling", "rolling_horizon": 1, "rolling_overlap": 0},
        {"sclopf": True, "sclopf_include_all_lines": True},
    ],
    ids=str,
)
@pytest.mark.parametrize("load", [50.0, 9e3], ids=["runs", "fails"])
def test_a_run_leaves_every_control_as_the_user_set_it(config, load):
    n = _net()
    n.add("Line", "am2", bus0="a", bus1="mid", x=10.0, r=1.0, s_nom=100.0)
    n.add("Line", "mb2", bus0="mid", bus1="b", x=10.0, r=1.0, s_nom=100.0)
    n.generators["control"] = pd.Series(OWN)
    n.buses.loc["a", "control"] = "Slack"  # which a power flow alone asks for
    n.loads.loc["load", "p_set"] = load
    seen = []
    status = run_simulation(
        SolverConfig(**config),
        n,
        threading.Lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: seen.append(n.generators.control.to_dict()),
    )
    if load == 50.0:
        assert status[0] == "ok", status
    assert n.generators.control.to_dict() == OWN


def test_the_record_of_a_runs_inputs_has_the_users_controls():
    """Not the marks that the solve set."""
    from services import workflow_tools

    n, seen = _net(), []
    original = workflow_tools._record_solve_inputs
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            workflow_tools,
            "_record_solve_inputs",
            lambda net, cfg: (
                seen.append(set(net.generators.control)),
                original(net, cfg),
            ),
        )
        _run(n, "")
    assert seen and all(controls == {"PQ"} for controls in seen)


def test_the_check_of_the_outage_list_leaves_the_controls_alone():
    n = _net()
    validate_for_run(n, SolverConfig(sclopf=True, sclopf_include_all_lines=True))
    assert set(n.generators.control) == {"PQ"}


def test_a_generator_that_is_gone_or_new_does_not_disturb_the_others():
    n = _net()
    with own_controls.kept(n):
        n.generators["control"] = "Slack"
        n.remove("Generator", "ga")
        n.add("Generator", "new", bus="a", control="PV")
    assert n.generators.control.to_dict() == {
        "small": "PQ",
        "large": "PQ",
        "gc": "PQ",
        "new": "PV",
    }


@pytest.mark.parametrize("control", ["PV", "Slack"])
def test_a_former_slack_that_held_its_voltage_goes_on_holding_it(control):
    n = _net()
    n.generators.loc["ga", "control"] = control
    assert _flow(n, "b")[1]["a"] == pytest.approx(1.0)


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
    assert n.sub_networks.slack_bus.tolist() == ["b", "c"]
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
        slack[bus] = n.sub_networks.slack_bus.tolist()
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
    assert n.sub_networks.slack_bus.tolist() == ["b", "mid2"]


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
