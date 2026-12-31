"""Real queue, isolated projects, one dispatcher versus four (long-run tests)."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import threading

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


def test_mixed_job_figures(client, made, hub, user_and_db, bound_ctx, monkeypatch):
    """Compare native outputs of three other queue kinds under contention.

    Each chain stays serial internally. Let its first job meet the other
    projects in the dispatchers, without replacing any solve or result.
    """
    from services import campus_electrical_service as campus
    from services import ic_sensitivity, run_evidence
    from tests.test_ic_sensitivity_e2e import _run_case, _solve
    from tests.test_scenario_bundle_routes import URL, _wait_run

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

        def synchronized(job):
            with lock:
                first = job.kind not in seen
                seen.add(job.kind)
            if first:
                together.wait()
            return real(job)

        with monkeypatch.context() as mp:
            mp.setattr(sq, "MAX_CONCURRENT_SOLVES", workers)
            mp.setattr(queue, "_run_job", synchronized)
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
                result = campus.get_state(hub)["results"]
                assert result["transformers"]
                evidence = run_evidence._load_run(root, project_id, step["run_id"])
                metrics = evidence["metrics"]
                assert metrics["npv"]["value"] is not None
                comparison = client.get(URL).json()["comparison"]
                costs = {row["option_id"]: row["cost"] for row in comparison["rows"]}
                assert comparison["judged"] == 3 and len(set(costs.values())) == 3
                return result["transformers"], metrics, costs
            finally:
                together.abort()
                queue.reset_for_tests()

    assert batch(1) == batch(4)
