"""Real queue, isolated projects, one dispatcher versus four (long-run tests)."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import threading
from copy import deepcopy
from pathlib import Path

import pypsa
import pytest

from routers.projects import _saved_results_state
from services import solve_queue as sq
from services import solver_service
from tests.conftest import build_network
from tests.test_scenario_bundle_routes import baseline, eh_base, made  # noqa: F401
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401
from tests.test_solve_queue import _save_project, _wait_for_terminal

pytestmark = [pytest.mark.slow, pytest.mark.live_solve]


def test_four_saved_solves(
    client, install_network, tmp_projects_dir, project_storage_dir, monkeypatch
):
    queue = sq.solve_queue
    real = solver_service.run_simulation

    def batch(workers):
        names = [f"Compare-{workers}-{i}" for i in range(1, 5)]
        for i, name in enumerate(names, 1):
            n = build_network()
            n.generators.loc[
                "gas", ["p_nom", "p_nom_extendable", "p_nom_max", "capital_cost"]
            ] = (0.0, True, 10.0 + i, 1.0)
            n.loads.at["L1", "p_set"] = 40.0 + 2 * i
            install_network(n, name=name)
            r = client.put("/api/simulation/solver_config", json={"voll": 1000.0 + i})
            assert r.status_code == 200, r.text
            _save_project(client, name)

        together = threading.Barrier(workers, timeout=120)

        def synchronized(config, *args, **kwargs):
            # Don't infer overlap merely from asking for four dispatchers.
            together.wait()
            return real(config, *args, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(sq, "MAX_CONCURRENT_SOLVES", workers)
            mp.setattr(solver_service, "run_simulation", synchronized)
            queue.reset_for_tests()
            try:
                jobs = []
                for name in names:
                    response = client.post(
                        "/api/simulation/queue", json={"project_id": name}
                    )
                    assert response.status_code == 200, response.text
                    jobs.append(response.json()["id"])
                done = [_wait_for_terminal(jid, timeout=300) for jid in jobs]
                assert all(job["status"] == "completed" for job in done), done
                figures = []
                for i, (name, job) in enumerate(zip(names, done), 1):
                    path = project_storage_dir(name)
                    solved = pypsa.Network(str(path / "network.nc"))
                    lost = _saved_results_state(path)["last_lost_load"]
                    # Solar supplies 30 MW. The gas candidate builds to its
                    # cap and leaves i MW unserved in each of four hours.
                    size = solved.generators.at["gas", "p_nom_opt"]
                    assert job["objective"] is not None
                    assert size == 10 + i
                    assert lost["lost_load_total_mwh"] == 4 * i
                    assert lost["lost_load_cost_eur"] == 4 * i * (1000 + i)
                    figures.append(
                        (
                            size,
                            job["objective"],
                            lost["lost_load_total_mwh"],
                            lost["lost_load_cost_eur"],
                        )
                    )
                return figures
            finally:
                together.abort()
                queue.reset_for_tests()

    assert batch(1) == batch(4)


def _without_run_metadata(value):
    if isinstance(value, dict):
        return {
            key: _without_run_metadata(item)
            for key, item in value.items()
            if key
            not in {
                "artefact_id",
                "run_id",
                "started_at",
                "finished_at",
                "elapsed_s",
                "wall_time_s",
            }
        }
    if isinstance(value, list):
        return [_without_run_metadata(item) for item in value]
    return value


def _mixed_figures(campus_state, comparison, fork_results, fork_solves, metrics):
    return _without_run_metadata(
        {
            "campus": campus_state["results"],
            "hub_cost": campus_state["hub_cost"],
            "investment_case": metrics,
            "bundle_comparison": comparison,
            "bundle_results": fork_results,
            "bundle_solves": fork_solves,
        }
    )


def _solved_figures(network, state):
    from services.serialization import clean_scalar

    nominal = {
        "generators": "p_nom_opt",
        "links": "p_nom_opt",
        "lines": "s_nom_opt",
        "storage_units": "p_nom_opt",
        "stores": "e_nom_opt",
        "transformers": "s_nom_opt",
    }
    lost = state["last_lost_load"]
    return {
        "sizes": {
            component: {
                name: clean_scalar(float(size))
                for name, size in network.components[component].static[attr].items()
            }
            for component, attr in nominal.items()
        },
        "objective": network.objective,
        "lost_load": {
            key: lost[key] for key in ("lost_load_total_mwh", "lost_load_cost_eur")
        },
    }


def test_mixed_figure_comparison_preserves_financial_and_physical_outputs():
    campus = {
        "results": {"transformers": [{"size": 25}], "compliance": {"unserved": 1}},
        "hub_cost": {"total": 300},
    }
    comparison = {"rows": [{"option_id": "future-1", "cost": 250}], "judged": 1}
    forks = [
        {
            "run_id": "first",
            "artefact_id": "table#first",
            "lifecycle_cost": {"total": 250, "opex": 100},
        }
    ]
    solves = [{"sizes": {"grid": 20}, "lost_load": {"mwh": 2}}]
    metrics = {"npv": {"value": 2}}
    original = _mixed_figures(campus, comparison, forks, solves, metrics)

    next_forks = deepcopy(forks)
    next_campus = deepcopy(campus)
    next_campus["results"]["elapsed_s"] = 8
    next_forks[0].update(run_id="second", artefact_id="table#second")
    assert (
        _mixed_figures(next_campus, comparison, next_forks, solves, metrics) == original
    )
    assert _mixed_figures(campus, comparison, next_forks, solves, metrics) == original

    next_campus["results"]["compliance"]["unserved"] = 3
    assert _mixed_figures(next_campus, comparison, forks, solves, metrics) != original
    next_forks[0]["lifecycle_cost"]["opex"] = 101
    assert _mixed_figures(campus, comparison, next_forks, solves, metrics) != original
    next_solves = deepcopy(solves)
    next_solves[0]["lost_load"]["mwh"] = 4
    assert _mixed_figures(campus, comparison, forks, next_solves, metrics) != original
    next_solves[0]["lost_load"]["mwh"] = 2
    next_solves[0]["sizes"]["grid"] = 21
    assert _mixed_figures(campus, comparison, forks, next_solves, metrics) != original


def test_ipp_memory_input_binds_the_shipped_hourly_prices():
    from project_templates import eh_templates
    from routers.projects import _solver_config_from_dict
    from services.validation_service import validate_for_run
    from smoke.memory_per_run import _bind_ipp_prices

    template = "eh_ipp_hybrid"
    network = eh_templates.BUILDERS[template]()
    settings = eh_templates.solver_config(template)
    _bind_ipp_prices(network, settings)
    errors = [
        issue
        for issue in validate_for_run(network, _solver_config_from_dict(settings))
        if issue.severity == "error"
    ]
    assert not errors, errors


def test_mixed_job_figures(client, made, hub, user_and_db, bound_ctx, monkeypatch):
    """Compare native outputs of three other queue kinds under contention.

    Each chain stays serial internally. Let its first job meet the other
    projects in the dispatchers, without replacing any solve or result.
    """
    from routers import projects
    from services import campus_electrical_service as campus
    from services import ic_sensitivity, run_evidence
    from services.study_chain import bundle_chain, bundle_run
    from tests.test_ic_sensitivity_e2e import _run_case, _solve
    from tests.test_scenario_bundle_routes import URL, _wait_run

    # Save a tight supply limit so the high-growth fork actually sheds load.
    for slot, directory in enumerate(made.dirs, 1):
        fork = f"Tool Baseline-future-{slot}"
        ctx = ic_sensitivity._load_saved(str(directory), fork)
        ctx.network.generators.at["G1", "p_nom"] = 7.0
        ctx.solver_state["solver_config"].voll = 1000.0
        projects._save_context(ctx, fork, storage_dir=directory)

    _, user = user_and_db
    campus.draft(hub)
    name = "IC comparison"
    created = client.post(
        "/api/projects/from_template/eh_datacenter", params={"name": name}
    )
    assert created.status_code == 200, created.text
    assert client.post(f"/api/projects/{name}").status_code == 200
    _solve(client)
    _save_project(client, name)
    _run_case(client)
    queue = sq.solve_queue
    real = queue._run_job
    args = {"driver": "capex", "side": "high"}

    def batch(workers):
        seen = set()
        lock = threading.Lock()
        together = threading.Barrier(min(3, workers), timeout=180)
        fork_solves = {}
        run_queued = bundle_run.run_queued

        def synchronized(job):
            with lock:
                first = job.kind not in seen
                seen.add(job.kind)
            if first:
                together.wait()
            return real(job)

        def record_fork_solve(job, stop_event):
            def observe(config, network, *args, state_update, **kwargs):
                captured = {}

                def record_state(**state):
                    captured.update(state)
                    state_update(**state)

                result = solver_service.run_simulation(
                    config, network, *args, state_update=record_state, **kwargs
                )
                if result[0] in ("ok", "optimal"):
                    fork_solves[Path(job.storage_dir).resolve()] = _solved_figures(
                        network, captured
                    )
                return result

            return run_queued(job, stop_event, solve=observe)

        with monkeypatch.context() as mp:
            mp.setattr(sq, "MAX_CONCURRENT_SOLVES", workers)
            mp.setattr(queue, "_run_job", synchronized)
            mp.setattr(bundle_run, "run_queued", record_fork_solve)
            queue.reset_for_tests()
            try:
                with bound_ctx(client):
                    root, project_id, _ = run_evidence._authority()
                    with ic_sensitivity.card_scope(ic_sensitivity.card(args)):
                        step = ic_sensitivity.queue_step(args, user_id=user.id)
                campus_job = campus.enqueue_run(hub, {"k": 1, "invest": False}, user)
                response = client.post(f"{URL}/run")
                assert response.status_code == 200, response.text
                for job in (step["job_id"], campus_job["id"]):
                    done = _wait_for_terminal(job, timeout=600)
                    assert done["status"] == "completed", done
                run = _wait_run(client, timeout=600)
                assert run["status"] == "done", run
                assert seen == {
                    sq.KIND_IC_SENSITIVITY,
                    sq.KIND_CAMPUS,
                    sq.KIND_SCENARIO_BUNDLE,
                }
                campus_state = campus.get_state(hub)
                assert campus_state["results"]["transformers"]
                evidence = run_evidence._load_run(root, project_id, step["run_id"])
                metrics = evidence["metrics"]
                assert metrics["npv"]["value"] is not None
                comparison = client.get(URL).json()["comparison"]
                costs = {row["option_id"]: row["cost"] for row in comparison["rows"]}
                assert comparison["judged"] == 3 and len(set(costs.values())) == 3
                fork_results = [
                    bundle_chain.read_result(directory) for directory in made.dirs
                ]
                assert all(
                    row and row["lifecycle_cost"] and row["figures"]
                    for row in fork_results
                )
                solves = [
                    fork_solves[Path(directory).resolve()] for directory in made.dirs
                ]
                assert all(
                    solve["sizes"]["generators"] and solve["objective"] is not None
                    for solve in solves
                )
                # Two hours at 5, 6 and 7.5 MW against a 7 MW generator.
                assert [
                    solve["lost_load"]["lost_load_total_mwh"] for solve in solves
                ] == [0, 0, 1]
                assert [
                    solve["lost_load"]["lost_load_cost_eur"] for solve in solves
                ] == [0, 0, 1000]
                return _mixed_figures(
                    campus_state, comparison, fork_results, solves, metrics
                )
            finally:
                together.abort()
                queue.reset_for_tests()

    assert batch(1) == batch(4)
