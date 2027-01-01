"""The AC power flow is refused for a project with investment periods, on every way to it (E3-11).

It would count each line, transformer and generator in every period. Two lines of 40 MW of load, the second
built in 2040: the plan has 40 / 0 MW in 2030, the flow 20 / 20, so an early overload would stay hidden.
"""

import ast
import io
import queue
import threading
from pathlib import Path

import pandas as pd
import pypsa
import pytest

from services.period_utils import has_stages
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


def test_the_plan_itself_still_runs():
    n = staged_lines()
    assert _run(n, multi_investment_periods=True)[0] == ("ok", "optimal")
    assert n.lines_t.p0.round(6).to_dict("list") == {
        "old": [40.0, 20.0],
        "new": [0.0, 20.0],
    }


#: Each function that starts an AC power flow, and what refuses a staged network before it.
STARTS_THE_FLOW = {
    (
        "routers/simulation.py",
        "_worker",
    ): "ac_pf_refusal, in the route",  # no refusal of stages: per period
    ("services/solver_service.py", "run_simulation"): "validate_for_run",
    (
        "services/ac_pf_service.py",
        "flow",
    ): "the flow that _flow_and_capture hands pf_parts or pf_stages",
    (
        "services/solver/pf_parts.py",
        "solve",
    ): "runs the flow that the two before hand it",
    (
        "services/solver/pf_stages.py",
        "solve",
    ): "one flow per period, of what they hand it",
}


def _callers(names: set, *folders: Path, skip: tuple = ()) -> set:
    """``(file, function)`` of every call of one of ``names``."""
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
                if name in names:
                    found.add((rel, inner))
            walk(child, rel, inner)

    for folder in folders:
        root = BACKEND if folder.is_relative_to(BACKEND) else folder.parent
        for path in folder.rglob("*.py"):
            rel = path.relative_to(root).as_posix()
            if rel not in skip:
                walk(ast.parse(path.read_text(encoding="utf-8")), rel, "")
    return found


APP = [BACKEND / folder for folder in ("routers", "services", "harness")]


def test_no_other_function_starts_the_flow():
    found = _callers(
        {"run_ac_pf_stage", "run_pf", "_run_pf", "pf"},
        *APP,
        # The flow itself: `run_pf`, and the reactive limits that it hands its own call to.
        skip=("services/solver/pf_seed.py", "services/solver/pf_reactive.py"),
    )
    assert found == set(STARTS_THE_FLOW)
    # So nothing else may hand it one.
    assert "pf_reactive.run(" not in "".join(
        path.read_text(encoding="utf-8")
        for folder in APP
        for path in folder.rglob("*.py")
        if path.name != "pf_seed.py"
    )


#: Each function that hands a project's network to gridspine, whose own load flows, N-1 screens and exports for
#: PSS/E and PowerFactory are not refused, and which period it takes. gridspine never starts PyPSA's flow on it.
_CAMPUS = "one hour of one named period, with the cables and transformers in service in it (E3-14)"
READS_FOR_GRIDSPINE = {
    (
        "gridspine/drivers/year_study.py",
        "dispatch_from_network",
    ): "the hours of every period in a row, "
    "dispatch only: the lines are those of the 39-bus reference grid",
    ("gridspine/drivers/campus_study.py", "draft_from_project"): _CAMPUS,
    ("gridspine/drivers/campus_study.py", "prepare_campus"): _CAMPUS,
    ("gridspine/drivers/campus_study.py", "_unchanged_project"): _CAMPUS,
    ("services/campus_island_sync.py", "_network_and_layout"): _CAMPUS,
    (
        "services/campus_island_cuts.py",
        "refresh_ratings",
    ): "the sizes for the campus file, no flow",
    ("services/campus_electrical_service.py", "_write_island_tables"): _CAMPUS,
    (
        "services/campus_electrical_service.py",
        "_read_site_kinds",
    ): "names only, no flow",
    (
        "services/campus_electrical_service.py",
        "_read_site_names",
    ): "names and sizes only, no flow",
    (
        "services/campus_electrical_service.py",
        "_read_site_demands",
    ): "the demands as entered, no flow",
    (
        "services/campus_electrical_service.py",
        "_read_pf_on_loads",
    ): "the names and power factors of the loads, no flow",
    (
        "services/campus_electrical_service.py",
        "_read_site_infinite",
    ): "the names of what is infinite, no flow",
    (
        "services/campus_electrical_service.py",
        "_read_later_branches",
    ): "the years in service of cables and transformers, no flow",
    ("services/campus_island_cuts.py", "get_cuts"): _CAMPUS,
}


def test_every_way_of_a_project_into_gridspine_is_known():
    gridspine = BACKEND.parents[1] / "gridspine"
    assert _callers({"load_solved_network"}, *APP, gridspine) == set(
        READS_FOR_GRIDSPINE
    )
    assert _callers({"pf", "lpf"}, gridspine) == set()


def test_a_stored_run_of_the_flow_alone_reads_out_of_date():
    n = staged_lines()
    n.meta[solve_rules.META_KEY] = {}
    assert solve_rules.outdated(n, SolverConfig(mode="pf")) == (
        "power_flow_with_stages",
    )
    assert solve_rules.outdated(n, SolverConfig(multi_investment_periods=True)) == ()
    flat = pypsa.Network()
    assert solve_rules.outdated(flat, SolverConfig(mode="pf")) == ()


def test_only_a_stored_flow_of_a_staged_project_is_taken_out():
    from services.ac_pf_service import without_staged_flow

    flow = {"ac_pf_results": {"x": 1}}
    n = staged_lines()
    assert without_staged_flow(n, {}, False) == {}
    assert without_staged_flow(n, flow, False)["ac_pf_results"] is None  # no table
    n.buses_t.v_mag_pu["a"] = 1.0
    changed = without_staged_flow(n, {}, False)  # its tables alone, no record
    assert changed["ac_pf_error"] == AC_PF_NO_STAGES
    assert n.buses_t.v_mag_pu.empty

    flat = pypsa.Network()
    flat.add("Bus", "a")
    flat.buses_t.v_mag_pu["a"] = 1.0
    assert without_staged_flow(flat, flow, False) == {}
    assert list(flat.buses_t.v_mag_pu) == ["a"]


def test_stages_are_read_from_the_periods_or_the_hours():
    n = pypsa.Network()
    assert not has_stages(n)
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], range(2)]))
    assert has_stages(n)
    assert has_stages(staged_lines())


#: How a stored flow over investment periods sits in a project saved before the refusal.
STORED = ("beside the plan", "over the plan", "on its own")


def _save_with_a_flow(
    client, name, how, monkeypatch, install_network, session_ctx, old=True
):
    """Solve and save the staged project; with ``how`` the flow ran too, as it did before it ran per period."""
    from services.solver import pf_stages

    n = staged_lines()
    config = {"multi_investment_periods": how != "on its own"}
    by_period = pf_stages.periods
    if how in STORED:
        if old:
            monkeypatch.setattr(
                pf_stages, "periods", lambda n: None
            )  # one flow over everything
        config |= (
            {"mode": "pf"} if how == "on its own" else {"run_ac_pf_after_lopf": True}
        )
    install_network(n, name=name)
    ctx = session_ctx(client)
    log = queue.SimpleQueue()
    if how != "never":
        status = run_simulation(
            SolverConfig(**config),
            ctx.network,
            ctx.mutation_lock,
            threading.Event(),
            log,
            state_update=lambda **k: ctx.solver_state.update(k),
        )
        assert status[0] == "ok"
        ctx.solver_state.update(
            status="completed",
            condition=status[1],
            solver_config=SolverConfig(**config),
        )
    n = ctx.network
    if how == "over the plan":  # as saved before the plan's tables were kept
        for key, table in ctx.solver_state["ac_pf_results"].items():
            tables, attr = key.split(".")
            setattr(getattr(n, tables), attr, table.copy())
        ctx.solver_state["lopf_results"] = None
    saved = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert saved.status_code == 200, saved.text
    if how in STORED and old:
        assert n.lines_t.p0["new"].iloc[0] == pytest.approx(
            0.0 if how == "beside the plan" else 20.0, abs=0.1
        )
        monkeypatch.setattr(pf_stages, "periods", by_period)
    install_network(pypsa.Network())


def _workbook(client, name, ctx):
    answer = client.get("/api/io/export/excel")
    assert answer.status_code == 200, answer.text
    sheets = pd.read_excel(io.BytesIO(answer.content), sheet_name=None)
    return {
        k: v.to_dict("list")
        for k, v in sheets.items()
        if k.startswith(("lines-p", "lines-q", "buses-", "generators-"))
    }


def _report(client, name, ctx):
    from services.reports import network_chapters

    sources = network_chapters.read_sources()
    return (
        None
        if sources is None
        else {
            k: v for k, v in sources["reads"].items() if k in ("loadflow", "dispatch")
        }
    )


def _readiness(client, name, ctx):
    from services import run_grid_pf

    seen = run_grid_pf.read(ctx)
    return repr(run_grid_pf.loading(ctx, seen))


def _get(path):
    def read(client, name, ctx):
        answer = client.get(path)
        body = answer.json() if answer.content else None
        if isinstance(body, dict):  # they also name the solver settings, which differ
            body = {
                k: v for k, v in body.items() if k not in {"evidence_token", "binding"}
            }
        return answer.status_code, body

    return read


READERS = {
    "report": _report,
    "workbook": _workbook,
    "grid readiness": _readiness,
    "map, lines": _get("/api/results/lines"),
    "map, lines of the flow": _get("/api/results/lines?source=ac_pf"),
    "map, voltages": _get("/api/results/voltages?source=ac_pf"),
    "load flow page": _get("/api/results/loadflow-view"),
    "load flow page, the flow": _get("/api/results/loadflow-view?source=ac_pf"),
    "losses": _get("/api/results/losses"),
    "losses of the flow": _get("/api/results/losses?source=ac_pf"),
    "a bus": _get("/api/results/asset/Bus/b?source=ac_pf"),
}


def _of_the_project(path):
    def read(client, name, ctx):
        answer = client.get(f"/api/projects/{name}/{path}")
        body = answer.json() if answer.content else {}
        #: the names, the times and the length of the solve differ between two saves
        own = {"name", "project", "created_at", "last_saved", "solve_time"}
        return {k: v for k, v in body.items() if k not in own}

    return read


#: The same for a project that is not open.
UNOPENED = {
    "compare, state": _of_the_project("compare-state"),
    "compare, results": _of_the_project("results-summary"),
    "queue": _of_the_project("results_bundle"),
    "queue, the flow": _of_the_project("results_bundle?source=ac_pf"),
}


def _read_all(client, name, ctx, readers=READERS):
    return {reader: read(client, name, ctx) for reader, read in readers.items()}


@pytest.fixture
def after_a_load(client, api_project, install_network, session_ctx, monkeypatch):
    """What each reader gives after a load: ``how`` the flow is stored, None for a plan alone, "never" unsolved."""

    def give(how):
        name = api_project("staged")
        _save_with_a_flow(client, name, how, monkeypatch, install_network, session_ctx)
        loaded = client.get(f"/api/projects/{name}")
        assert loaded.status_code == 200, loaded.text
        ctx = session_ctx(client)
        return ctx.solver_state, ctx.network, _read_all(client, name, ctx)

    return give


@pytest.mark.parametrize("how", STORED)
def test_a_stored_flow_leaves_no_reader_a_figure_after_a_load(how, after_a_load):
    """Beside the plan, every reader gives what it gives for the plan alone; else what it gives before a solve."""
    _, _, expected = after_a_load(None if how == "beside the plan" else "never")
    has_plan = bool(expected["workbook"].get("lines-p0"))
    assert has_plan == (how == "beside the plan")
    state, n, shown = after_a_load(how)
    if how == "beside the plan":
        for reader in ("grid readiness", "load flow page, the flow"):
            assert AC_PF_NO_STAGES in str(shown.pop(reader)), reader
    for reader in shown:
        assert shown[reader] == expected[reader], reader
    assert state["ac_pf_error"] == AC_PF_NO_STAGES
    assert state["ac_pf_results"] is None and state["ac_pf_slack_bus_used"] is None
    assert n.buses_t.v_mag_pu.columns.empty
    assert (state["status"], state["condition"]) == (
        ("completed", "optimal") if how == "beside the plan" else ("idle", None)
    )


@pytest.mark.parametrize("how", STORED)
def test_a_stored_flow_leaves_no_figure_of_a_project_that_is_not_open(
    how,
    client,
    api_project,
    install_network,
    session_ctx,
    monkeypatch,
    project_row,
    project_storage_dir,
):
    """Beside the plan, Compare and the queue show the plan; else the project reads as not solved, and why."""

    def read(how):
        name = api_project("staged")
        _save_with_a_flow(client, name, how, monkeypatch, install_network, session_ctx)
        return name, _read_all(client, name, None, UNOPENED)

    beside = how == "beside the plan"
    _, expected = read(None if beside else "never")
    name, shown = read(how)
    if beside:
        assert expected["queue"]["line_loading"]["data"][0] == pytest.approx([40, 0])
        assert expected["compare, results"]["has_solve"]
    for reader, body in shown.items():
        assert body.pop("unsolved_reason") == (None if beside else AC_PF_NO_STAGES)
        if reader.startswith("queue") and not beside:
            assert not body.pop("available") and not any(
                body.pop("source_available").values()
            )
            assert {k for k, v in body.items() if v} == {"source", "carriers"}, reader
            continue
        expected[reader].pop("unsolved_reason")
        if reader == "compare, results" and not beside:
            # The plan's own sizes are still in the file, marked as not available.
            for side in (body, expected[reader]):
                assert side.pop("capacity")["available"] is False
        assert body == expected[reader], reader
    # A study that reads the saved file is refused with the same reason.
    from fastapi import HTTPException

    from services.campus_electrical_service import _job_network
    from services.gridspine_service import StudyConfig, _require_solved_source

    row, saved = project_row(name), project_storage_dir(name) / "network.nc"
    for ask in (
        lambda: _job_network(row, None),
        lambda: _require_solved_source(
            StudyConfig(outdir=str(saved.parent), from_network=str(saved)), name
        ),
    ):
        if beside:
            ask()
            continue
        with pytest.raises(HTTPException) as refused:
            ask()
        assert refused.value.status_code == 422
        assert (
            refused.value.detail == f"Project '{name}' is not solved. {AC_PF_NO_STAGES}"
        )


@pytest.mark.parametrize("how", ("on its own", "beside the plan"))
def test_a_flow_that_ran_per_period_is_kept_by_save_copy_and_import(
    how, client, api_project, install_network, session_ctx, monkeypatch
):
    name = api_project("staged")
    _save_with_a_flow(
        client, name, how, monkeypatch, install_network, session_ctx, old=False
    )

    def kept(project):
        loaded = client.get(f"/api/projects/{project}")
        assert loaded.status_code == 200, loaded.text
        ctx = session_ctx(client)
        assert ctx.solver_state.get("ac_pf_error") is None
        assert ctx.network.meta["ac_pf_by_period"]["periods"]
        # the line that is built in 2040 carries nothing in 2030
        flows = (
            ctx.network.lines_t.p0
            if how == "on its own"
            else ctx.solver_state["ac_pf_results"]["lines_t.p0"]
        )
        assert flows.loc[2030]["new"].abs().max() == 0.0
        assert flows.loc[2040]["new"].abs().max() > 1.0

    kept(name)
    copied = client.post(
        f"/api/projects/{name}-copy", params={"force": True, "rebind": True}
    )
    assert copied.status_code == 200, copied.text
    install_network(pypsa.Network())
    kept(f"{name}-copy")

    bundle = client.get(f"/api/projects/{name}/bundle")
    assert bundle.status_code == 200, bundle.text
    imported = client.post(
        "/api/projects/import_bundle",
        params={"name": f"{name}-imported"},
        files={"file": ("p.pypsaproj.zip", bundle.content, "application/zip")},
    )
    assert imported.status_code == 200, imported.text
    install_network(pypsa.Network())
    kept(f"{name}-imported")


def _one_period(year):
    n = staged_lines()
    m = pypsa.Network()
    m.set_snapshots(pd.date_range("2030-01-01", periods=1, freq="h"))
    m.set_investment_periods([year])
    for c in ("Carrier", "Bus", "Generator", "Load", "Line"):
        table = n.c[c].static
        m.add(
            c,
            table.index,
            **{
                k: table[k]
                for k in table
                if k not in {"sub_network", "obj"} and not k.endswith("_opt")
            },
        )
    return m


@pytest.mark.parametrize(
    "way",
    [{"mode": "pf"}, {"run_ac_pf_after_lopf": True}],
    ids=["alone", "after the solve"],
)
def test_one_period_in_which_everything_stands_has_a_flow(way):
    """Only a part outside that period would be counted wrongly."""
    n = _one_period(2040)
    assert _run(n, multi_investment_periods=True, **way)[0][0] == "ok"
    assert n.lines_t.p0.iloc[0].round(1).to_dict() == {"old": 20.0, "new": 20.0}
    early = _one_period(2030)
    assert _run(early, multi_investment_periods=True, **way)[0][0] == "ok"
    assert early.meta["ac_pf_by_period"]["out"] == {
        "2030": {"Line": ["new"]}
    }  # the flow by period, without the line of 2040


def test_a_line_without_a_year_stands_in_the_one_period():
    n = _one_period(2040)
    n.lines.loc["old", ["build_year", "lifetime"]] = [0, 25.0]
    assert _run(n, multi_investment_periods=True, mode="pf")[0][0] == "ok"
