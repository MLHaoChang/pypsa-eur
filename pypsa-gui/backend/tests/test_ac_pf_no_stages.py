"""The AC power flow is refused for a project with investment periods, on every way to it (E3-11).

It would count each line, transformer and generator in every period. Two lines of 40 MW of load, the second
built in 2040: the plan has 40 / 0 MW in 2030, the flow 20 / 20, so an early overload would stay hidden.
"""

import ast
import queue
import threading
from pathlib import Path

import pandas as pd
import pypsa
import pytest

from services.solver import solve_rules
from services.solver_service import SolverConfig, run_simulation
from services.validation_service import AC_PF_NO_STAGES

BACKEND = Path(__file__).resolve().parents[1]


def staged_lines() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=1, freq="h"))
    n.set_investment_periods([2030, 2040])
    n.add("Carrier", "AC")
    n.add("Bus", ["a", "b"], v_nom=110.0, carrier="AC")
    n.buses.loc["a", "control"] = "Slack"
    n.add(
        "Generator",
        "g",
        bus="a",
        p_nom=100.0,
        marginal_cost=1.0,
        build_year=2030,
        lifetime=50,
        control="Slack",
        carrier="AC",
    )
    n.add("Load", "l", bus="b", p_set=40.0, carrier="AC")
    for name, year in (("old", 2030), ("new", 2040)):
        n.add(
            "Line",
            name,
            bus0="a",
            bus1="b",
            x=5.0,
            r=0.5,
            s_nom=100.0,
            build_year=year,
            lifetime=50,
            carrier="AC",
        )
    return n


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
    lines = []
    while not log.empty():
        lines.append(str(log.get()))
    return tuple(status), "\n".join(lines)


@pytest.mark.parametrize("staging", [True, False])
@pytest.mark.parametrize(
    "way",
    [{"mode": "pf"}, {"run_ac_pf_after_lopf": True}],
    ids=["alone", "after the solve"],
)
def test_a_run_with_the_flow_is_refused(way, staging):
    n = staged_lines()
    status, log = _run(n, multi_investment_periods=staging, **way)
    assert status == ("error", "validation_failed")
    assert AC_PF_NO_STAGES in log
    assert n.lines_t.p0.empty


def test_the_plan_itself_still_runs():
    n = staged_lines()
    assert _run(n, multi_investment_periods=True)[0] == ("ok", "optimal")
    assert n.lines_t.p0.round(6).to_dict("list") == {
        "old": [40.0, 20.0],
        "new": [0.0, 20.0],
    }


#: Each function that starts an AC power flow, and what refuses a staged network before it.
STARTS_THE_FLOW = {
    ("routers/simulation.py", "_worker"): "ac_pf_refusal, in the route",
    ("services/solver_service.py", "run_simulation"): "validate_for_run",
    (
        "services/ac_pf_service.py",
        "_flow_and_capture",
    ): "its caller run_ac_pf_stage is one of the two above",
    (
        "services/solver/pf_parts.py",
        "solve",
    ): "runs the flow that the two before hand it",
}


def test_no_other_function_starts_the_flow():
    found = set()

    def walk(node, rel, function):
        for child in ast.iter_child_nodes(node):
            inner = (
                child.name
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
                else function
            )
            if isinstance(child, ast.Call):
                name = getattr(child.func, "attr", None) or getattr(
                    child.func, "id", None
                )
                if (
                    name in {"run_ac_pf_stage", "run_pf", "_run_pf", "pf"}
                    and rel != "services/solver/pf_seed.py"
                ):
                    found.add((rel, inner))
            walk(child, rel, inner)

    for folder in ("routers", "services", "harness"):
        for path in (BACKEND / folder).rglob("*.py"):
            walk(
                ast.parse(path.read_text(encoding="utf-8")),
                path.relative_to(BACKEND).as_posix(),
                "",
            )
    assert found == set(STARTS_THE_FLOW)


def test_a_stored_run_of_the_flow_alone_reads_out_of_date():
    n = staged_lines()
    n.meta[solve_rules.META_KEY] = {}
    assert solve_rules.outdated(n, SolverConfig(mode="pf")) == (
        "power_flow_with_stages",
    )
    assert solve_rules.outdated(n, SolverConfig(multi_investment_periods=True)) == ()
    flat = pypsa.Network()
    assert solve_rules.outdated(flat, SolverConfig(mode="pf")) == ()


@pytest.mark.parametrize("lp_kept", [True, False])
def test_a_stored_flow_is_not_a_result_after_a_load(
    client, api_project, install_network, session_ctx, lp_kept
):
    """Saved before the refusal: the flow's tables, its slack bus and its convergence."""
    name = api_project("staged")
    n = staged_lines()
    assert _run(n, multi_investment_periods=True)[0] == ("ok", "optimal")
    install_network(n, name=name)
    flow = {"lines_t.p0": pd.DataFrame(20.0, index=n.snapshots, columns=["old", "new"])}
    plan = {"lines_t.p0": n.lines_t.p0.copy()}
    ctx = session_ctx(client)
    ctx.solver_state.update(
        status="completed",
        condition="lopf+ac_pf_ok",
        ac_pf_results=flow,
        ac_pf_convergence={"x": True},
        ac_pf_convergence_list=[],
        ac_pf_slack_bus_used="a",
        lopf_results=plan if lp_kept else None,
    )
    saved = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert saved.status_code == 200, saved.text
    install_network(pypsa.Network())
    loaded = client.get(f"/api/projects/{name}")
    assert loaded.status_code == 200, loaded.text

    status = client.get("/api/results/ac_pf/status").json()
    assert status == {
        "available": False,
        "failed": AC_PF_NO_STAGES,
        "failed_internally": False,
    }
    state = session_ctx(client).solver_state
    assert state.get("condition") == "optimal"
    assert (
        state.get("ac_pf_slack_bus_used") is None and state.get("lopf_results") is None
    )
    shown = client.get("/api/results/lines", params={"source": "ac_pf"}).json()
    assert shown["data"] == [[40.0, 0.0], [20.0, 20.0]]
