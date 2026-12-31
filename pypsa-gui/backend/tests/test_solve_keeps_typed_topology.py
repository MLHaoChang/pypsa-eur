"""
Engine check E2-22: a solve leaves the region label, the bus control and the generator control as typed, and keeps
its own answer beside them.
"""

import queue
import threading

import pypsa
import pytest
from routers.clustering import ClusterRequest, _build_busmap
from routers.io import _matpower_text
from routers.simulation import _state
from services.ac_pf_service import _pick_ac_pf_slack_bus, run_ac_pf_stage
from services.process_products import capture_key
from services.pypsa_service import PyPSAService
from services.solver import pf_parts
from services.solver import typed_topology as T
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import _check_pf, _check_sclopf


def _two_regions():
    """Four buses in a row; the dear generator is the first, so PyPSA takes it as the slack."""
    n = pypsa.Network()
    n.set_snapshots(range(2))
    for bus, label in (("a", "North"), ("b", "North"), ("c", ""), ("d", "")):
        n.add("Bus", bus, v_nom=110.0, sub_network=label, x=0.0, y=0.0)
    n.buses.loc["b", "control"] = "PV"
    for a, b in ("ab", "bc", "cd"):
        n.add("Line", a + b, bus0=a, bus1=b, x=1.0, r=0.1, s_nom=100.0)
    n.add("Generator", "dear", bus="a", p_nom=50.0, marginal_cost=90.0, control="PQ")
    n.add("Generator", "cheap", bus="d", p_nom=90.0, marginal_cost=10.0, control="PV")
    n.add("Load", "town", bus="c", p_set=40.0)
    return n


def _run(n, **config):
    return run_simulation(
        SolverConfig(**{"mode": "lopf"} | config),
        n,
        threading.RLock(),
        threading.Event(),
        queue.SimpleQueue(),
    )


def _solve(n):
    assert _run(n)[0] == "ok"
    return n


@pytest.fixture(scope="module")
def solved():
    n = _solve(_two_regions())
    n.model.solver_model = None
    return n


def test_what_was_typed_stays_and_the_solvers_answer_stands_beside_it(solved):
    assert solved.buses["sub_network"].tolist() == ["North", "North", "", ""]
    assert solved.buses["control"].tolist() == ["PQ", "PV", "PQ", "PQ"]
    assert solved.generators["control"].tolist() == ["PQ", "PV"]
    assert solved.buses["sub_network_solved"].tolist() == ["0"] * 4
    assert solved.buses["control_solved"].tolist() == ["Slack", "PQ", "PQ", "PV"]
    assert solved.generators["control_solved"].tolist() == ["Slack", "PV"]
    assert solved.sub_networks.empty and solved.generators_t.p["cheap"].sum() == 80.0


def test_a_solved_project_still_groups_its_buses_by_the_typed_region(solved):
    busmap = _build_busmap(solved.copy(), ClusterRequest(mode="region"))
    assert busmap["a"] == busmap["b"] == "North"
    assert busmap["c"] == busmap["d"] != "North"


def test_a_second_solve_gives_the_same_figures(solved):
    again = _solve(solved.copy())
    assert again.objective == pytest.approx(solved.objective)
    assert again.buses.equals(solved.buses)


def test_the_solvers_answer_is_no_input_of_the_lost_production_record(solved):
    before = capture_key(solved, "a", 1.0)
    n = solved.copy()
    n.buses["control_solved"], n.generators["control_solved"] = "PV", "PV"
    n.buses["sub_network_solved"] = "7"
    assert capture_key(n, "a", 1.0) == before
    n.generators.loc["dear", "control"] = "PV"
    assert capture_key(n, "a", 1.0) != before


def test_a_saved_and_opened_project_keeps_both(solved, tmp_path):
    solved.export_to_netcdf(tmp_path / "n.nc")
    n = pypsa.Network(tmp_path / "n.nc")
    assert n.buses["sub_network"].tolist() == ["North", "North", "", ""]
    assert n.buses["control_solved"].tolist() == ["Slack", "PQ", "PQ", "PV"]


def test_a_typed_slack_counts_before_the_solved_one(solved):
    n = solved.copy()
    assert T.bus_controls(n).tolist() == ["Slack", "PQ", "PQ", "PV"]
    assert _check_pf(n) == [] and _pick_ac_pf_slack_bus(n, SolverConfig()) == "a"
    n = solved.copy()
    n.buses.loc["d", "control"] = "Slack"
    assert T.bus_controls(n).tolist() == ["PQ", "PV", "PQ", "Slack"]
    assert _pick_ac_pf_slack_bus(n, SolverConfig()) == "d"


def test_the_matpower_file_names_the_slack_the_solve_found(solved):
    rows = _matpower_text(solved).split("mpc.bus = [")[1].split("]")[0]
    types = [int(r.split()[1]) for r in rows.strip().splitlines() if r.strip()]
    assert types == [3, 1, 1, 2]


def test_a_bus_added_after_the_solve_has_its_typed_control(solved):
    n = solved.copy()
    n.add("Bus", "new", v_nom=110.0, control="PV")
    assert T.bus_controls(n)["new"] == "PV"


def test_a_solve_that_stops_early_changes_and_adds_nothing():
    n = _two_regions()
    n.lines.loc["ab", "x"] = -1.0
    n.loads["bus"] = "nowhere"
    before = n.buses.copy(), n.generators.copy()
    assert _run(n)[0] != "ok"
    assert n.buses.equals(before[0]) and n.generators["control"].equals(
        before[1]["control"]
    )


TYPED = {
    "sub_network": ["North", "North", "", ""],
    "control": ["PQ", "PV", "PQ", "PQ"],
}
ANSWER = ["Slack", "PQ", "PQ", "PV"]


def test_an_infeasible_solve_of_buses_joined_by_links_only_keeps_what_was_typed():
    """PyPSA labels a bus on its own but adds no ``SubNetwork`` for it."""
    n = _two_regions()
    n.remove("Line", list(n.lines.index))
    for a, b in ("ab", "bc", "cd"):
        n.add("Link", a + b, bus0=a, bus1=b, p_nom=100.0)
    n.loads.loc["town", "p_set"] = 4000.0
    typed = T.typed_topology(n)
    assert "infeasible" in _run(n, voll=0.0)[1]
    for table, old in typed.items():
        assert getattr(n, table)[old.columns].equals(old)


def _keeps_both(n):
    assert {c: n.buses[c].tolist() for c in TYPED} == TYPED
    assert n.generators["control"].tolist() == ["PQ", "PV"]
    assert n.buses["control_solved"].tolist() == ANSWER
    assert n.generators["control_solved"].tolist() == ["Slack", "PV"]
    assert n.sub_networks.empty


def test_a_solve_with_the_ac_flow_after_it_keeps_both():
    n = _two_regions()
    assert _run(n, run_ac_pf_after_lopf=True)[0] == "ok"
    _keeps_both(n)
    assert _check_pf(n) == []
    assert _run(n, mode="pf")[0] == "ok"  # it still knows its slack
    _keeps_both(n)


def test_a_separate_ac_flow_keeps_both():
    n = _solve(_two_regions())
    n.buses[["control_solved", "sub_network_solved"]] = ""
    n.generators["control_solved"] = ""
    run_ac_pf_stage(n, SolverConfig(), queue.SimpleQueue())
    _keeps_both(n)
    busmap = _build_busmap(n, ClusterRequest(mode="region"))
    assert busmap["a"] == busmap["b"] != busmap["c"]


def test_an_ac_flow_that_fails_keeps_what_was_typed_and_the_last_answer(monkeypatch):
    n = _solve(_two_regions())

    def fails(m, flow, *_):
        m.determine_network_topology()
        for part in m.sub_networks.obj:
            part.find_bus_controls()
        raise RuntimeError("no flow")

    monkeypatch.setattr(pf_parts, "solve", fails)
    with pytest.raises(RuntimeError, match="no flow"):
        run_ac_pf_stage(n, SolverConfig(), queue.SimpleQueue())
    _keeps_both(n)


def test_the_check_with_n1_security_leaves_what_was_typed(client, monkeypatch):
    n = _two_regions()
    n.add("Line", "da", bus0="d", bus1="a", x=1.0, r=0.1, s_nom=100.0)
    PyPSAService.set_network(n)
    n = PyPSAService.get_network()
    before = n.buses.copy(), n.generators.copy(), n.lines.copy()
    config = SolverConfig(sclopf=True, sclopf_include_all_lines=True)
    monkeypatch.setitem(_state, "solver_config", config)
    r = client.post("/api/simulation/preflight")
    assert r.status_code == 200, r.text
    # The ring has as many lines as buses, so only the count of cases can speak of N-1.
    assert "sclopf_radial_subnet" not in r.text and _check_sclopf(n, config) == []
    for was, now in zip(before, (n.buses, n.generators, n.lines)):
        assert now.equals(was)
    assert n.sub_networks.empty


class _EditsWaiting:
    """A lock with one edit in line: it comes the moment the lock is free."""

    def __init__(self, edit):
        self._lock, self._edit = threading.Lock(), edit
        self.locked, self.acquire = self._lock.locked, self._lock.acquire

    def release(self):
        self._lock.release()
        edit, self._edit = self._edit, lambda: None
        edit()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.release()


@pytest.mark.parametrize("ends", ["ok", "infeasible", "raises"])
def test_an_edit_that_waits_for_the_run_stays(ends, monkeypatch):
    def fails(m, _):
        m.determine_network_topology()
        raise RuntimeError("no flow")

    monkeypatch.setattr(pf_parts, "solve", fails)
    n = _two_regions()
    if ends == "infeasible":
        n.loads.loc["town", "p_set"] = 900.0

    def edit():
        n.generators.loc["dear", "control"] = "Slack"
        n.buses.loc["c", "sub_network"] = "South"

    status, _ = run_simulation(
        SolverConfig(mode="pf" if ends == "raises" else "lopf"),
        n,
        _EditsWaiting(edit),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_: None,
    )
    assert (status == "ok") == (ends == "ok")
    assert n.generators.control.tolist() == ["Slack", "PV"]
    assert n.buses.sub_network.tolist() == ["North", "North", "South", ""]
    assert n.buses.control["b"] == "PV"


def test_grouping_by_region_leaves_the_controls_alone():
    n = _two_regions()
    before = T.typed_topology(n)
    busmap = _build_busmap(n, ClusterRequest(mode="region"))
    assert busmap.to_dict() == {
        "a": "North",
        "b": "North",
        "c": "auto:0",
        "d": "auto:0",
    }
    after = T.typed_topology(n)
    assert all(after[table].equals(before[table]) for table in before)
