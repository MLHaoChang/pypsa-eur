"""E1-48: a fault of a switched-off part becomes a note that names it; the run goes on without the part."""

import queue
import threading

import pandas as pd
import pypsa
import pytest

from services import validation_service
from services.solver import inactive_parts
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import validate_for_run
from tests.test_value_flow_reconciliation import PPA, _commercial, _network, _solve

inactive_parts.install()

NAN, INF = float("nan"), float("inf")
SIZE = {
    "Generator": "p_nom",
    "Link": "p_nom",
    "StorageUnit": "p_nom",
    "Store": "e_nom",
    "Line": "s_nom",
    "Transformer": "s_nom",
}


def _net(off=True) -> pypsa.Network:
    """Two of every kind of part; the second is called "off" and, with ``off``, is switched off."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", ["AC", "gas"])
    n.add("Bus", ["a", "b"], carrier="AC", v_nom=110.0)
    n.add("Load", ["l", "off"], bus="b", p_set=10.0)
    n.add(
        "Generator",
        ["g", "off"],
        bus="a",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=[5.0, 1.0],
        control="Slack",
    )
    n.add("Line", ["ln", "off"], bus0="a", bus1="b", x=0.1, r=0.01, s_nom=100.0)
    n.add("Transformer", ["tr", "off"], bus0="a", bus1="b", x=0.1, s_nom=100.0)
    n.add("Link", ["lk", "off"], bus0="a", bus1="b", p_nom=10.0)
    n.add("StorageUnit", ["su", "off"], bus="b", p_nom=1.0, max_hours=2.0)
    n.add("Store", ["st", "off"], bus="b", e_nom=1.0, marginal_cost=1.0)
    if off:
        for component in ("Load", *SIZE):
            n.c[component].static.loc["off", "active"] = False
    return n


def _faults():
    """(component, columns, code of the refusal)."""
    for component, size in SIZE.items():
        low = component.lower()
        sizable = {f"{size}_extendable": True, "capital_cost": 5.0}
        yield component, {size: NAN}, f"{low}_{size}_invalid"
        yield component, sizable | {f"{size}_max": INF}, f"{low}_{size}_bounds"
        yield (
            component,
            sizable | {f"{size}_min": 60.0, f"{size}_max": 50.0},
            f"{low}_{size}_bounds",
        )
        yield component, {"capital_cost": NAN}, "nonfinite_cost"
    yield "Load", {"p_set": NAN}, "load_p_set_invalid"
    yield "Line", {"x": 0.0}, "line_x_invalid"
    yield "Transformer", {"x": 0.0}, "transformer_x_invalid"
    yield "Line", {"r": NAN}, "nonfinite_input"
    yield "Generator", {"p_min_pu": 0.9, "p_max_pu": 0.1}, "generator_min_gt_max"
    yield "Link", {"p_min_pu": 0.9, "p_max_pu": 0.1}, "link_min_gt_max"
    yield "Store", {"e_min_pu": 0.9, "e_max_pu": 0.1}, "store_min_gt_max"
    yield "Generator", {"p_max_pu": NAN}, "nonfinite_bound"
    yield "Generator", {"efficiency": 0.0}, "generator_efficiency_invalid"
    yield "Link", {"efficiency": NAN}, "link_efficiency_invalid"
    yield "StorageUnit", {"efficiency_store": 0.0}, "storageunit_efficiency_invalid"
    yield "StorageUnit", {"max_hours": 0.0}, "storage_max_hours_invalid"
    yield "StorageUnit", {"state_of_charge_initial": 99.0}, "storage_soc_oob"
    yield "Store", {"standing_loss": NAN}, "nonfinite_efficiency"
    yield "Store", {"e_initial": NAN}, "nonfinite_storage_constant"
    yield (
        "Generator",
        {"committable": True, "min_up_time": -1},
        "gen_uc_param_invalid",
    )
    # a unit with a size to choose and no modules
    yield (
        "Generator",
        {"committable": True, "p_nom_extendable": True, "p_nom_max": 50.0},
        "gen_committable_extendable",
    )


FAULTS = list(_faults())
IDS = [f"{c} {' '.join(f'{k}={v}' for k, v in f.items())}" for c, f, _ in FAULTS]


def _with(fault, off):
    component, columns, code = fault
    n = _net(off)
    for column, value in columns.items():
        n.c[component].static.loc["off", column] = value
    found = [
        i
        for i in validate_for_run(n, SolverConfig())
        if (i.component_class, i.name, i.code) == (component, "off", code)
    ]
    return n, found


def _run(n, **config):
    log = queue.SimpleQueue()
    status = run_simulation(
        SolverConfig(**config),
        n,
        threading.Lock(),
        threading.Event(),
        log,
        state_update=lambda **_: None,
    )
    return tuple(status)


@pytest.mark.parametrize("fault", FAULTS, ids=IDS)
def test_the_part_in_service_is_refused_and_the_one_switched_off_is_noted(fault):
    _, found = _with(fault, off=False)
    assert "error" in {i.severity for i in found}
    refused = next(i for i in found if i.severity == "error")
    n, found = _with(fault, off=True)
    assert {i.severity for i in found} == {"warning"}
    noted = next(i for i in found if refused.message in i.message)
    assert noted.message.startswith("It is switched off")
    assert _run(n) == ("ok", "optimal")
    clean = _net()
    assert _run(clean) == ("ok", "optimal")
    assert n.objective == pytest.approx(clean.objective)


@pytest.mark.parametrize("mode", ["pf", "ac after the solve", "losses", "rolling"])
def test_the_other_ways_to_run_go_on_too(mode):
    config = {
        "pf": {"mode": "pf"},
        "ac after the solve": {"run_ac_pf_after_lopf": True},
        "losses": {"transmission_losses": 2},
        "rolling": {
            "solve_strategy": "rolling",
            "rolling_horizon": 1,
            "rolling_overlap": 0,
        },
    }[mode]
    n = _net()
    n.buses.loc["a", "control"] = "Slack"
    n.lines.loc["off", "x"] = 0.0
    n.transformers.loc["off", "x"] = 0.0
    n.generators.loc["off", ["p_nom", "marginal_cost"]] = NAN
    n.loads.loc["off", "p_set"] = NAN
    assert _run(n, **config)[0] == "ok"


def test_a_power_flow_refuses_the_line_in_service_and_notes_the_one_switched_off():
    found = {}
    for off in (False, True):
        n = _net(off)
        n.buses.loc["a", "control"] = "Slack"
        n.lines.loc["off", "x"] = 0.0
        issues = validate_for_run(n, SolverConfig(mode="pf"))
        found[off] = {i.severity for i in issues if i.name == "off"}
        assert (_run(n, mode="pf")[0] == "ok") is off
    assert "error" in found[False] and found[True] == {"warning"}


def test_what_was_a_note_already_keeps_its_words():
    """Only a refusal says that it does not stop the run because the part is off."""
    note, refusal = (
        validation_service.Issue(severity, "x", "Generator", "off", "Text.")
        for severity in ("warning", "error")
    )
    got = validation_service._notes_for_parts_that_are_off(_net(), [note, refusal])
    assert got[0] == note
    assert got[1].severity == "warning" and got[1].message.endswith(
        "switch it on: Text."
    )


@pytest.mark.parametrize("component", ["Load", *SIZE])
def test_a_missing_bus_stops_the_run_all_the_same(component):
    """PyPSA checks the buses of every part before it builds the model."""
    n = _net()
    n.c[component].static.loc[
        "off", "bus" if "bus" in n.c[component].static else "bus1"
    ] = "gone"
    assert "bus_ref_unknown" in {
        i.code for i in validate_for_run(n, SolverConfig()) if i.severity == "error"
    }


@pytest.mark.parametrize("component", ["Line", "Transformer"])
@pytest.mark.parametrize(
    "size",
    [
        {"s_nom": NAN},
        {"s_nom_extendable": True, "s_nom_max": INF, "capital_cost": 5.0},
    ],
    ids=["no size", "no largest size"],
)
def test_with_losses_the_size_of_a_branch_stops_the_run_all_the_same(component, size):
    """PyPSA's loss approximation reads the largest size of every branch."""
    n = _net()
    for column, value in size.items():
        n.c[component].static.loc["off", column] = value
    for losses, severity in ((0, "warning"), (2, "error")):
        found = validate_for_run(n, SolverConfig(transmission_losses=losses))
        assert severity in {
            i.severity
            for i in found
            if (i.component_class, i.name) == (component, "off")
        }
        assert (_run(n, transmission_losses=losses)[0] == "ok") is (losses == 0)


def test_a_fault_of_a_part_in_service_still_stops_a_solve_under_way():
    n = _net()
    n.generators.loc["off", "p_max_pu"] = NAN
    assert validation_service._check_nonfinite_bounds(n) == []
    n.generators.loc["g", "p_max_pu"] = NAN
    (issue,) = validation_service._check_nonfinite_bounds(n)
    assert issue.name == "g"


@pytest.mark.live_solve
def test_a_contract_on_a_switched_off_generator_does_not_stop_the_run(reset_backend):
    def solved(contracts, second):
        n = _network()
        n.generators.loc["pv", "active"] = False
        n.add("Generator", "pv2", bus="site", carrier="solar", p_nom=5.0)
        ppa = {**PPA, "asset_ids": second}
        n, _ = _solve(n, _commercial(contracts=[ppa] if contracts else []))
        return n.objective

    assert solved(True, ["pv"]) == pytest.approx(solved(False, []))
    # With one of its two generators on, the contract prices that one.
    assert solved(True, ["pv", "pv2"]) == pytest.approx(solved(True, ["pv2"]))
    assert solved(True, ["pv2"]) > solved(False, []) + 1
