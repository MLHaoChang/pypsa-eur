# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures imported by name
"""Results after a real HiGHS LP limit stop (E8-10, T5)."""

import hashlib

import pytest

from services import campus_electrical_service as ce
from services import project_registry, run_evidence
from services.provenance_graph import runs
from services.solver import partial_dispatch
from tests.test_campus_electrical_service import hub_network
from tests.test_saved_run_state import assert_results_withheld
from tests.test_saved_solve_gates import (  # noqa: F401 - fixtures
    RUN,
    _ok,
    hub,
    judged,
    refused,
    row,
    save,
    set_load,
    solve,
    wait_job,
)

STOPS = [
    ({"time_limit": 1e-6}, "time_limit"),
    ({"simplex_iteration_limit": 3, "presolve": "off"}, "iteration_limit"),
]
RESULTS = ("generators", "cost_breakdown")
WORKBOOK = "/api/results/workbook.xlsx"


def _stop(client, options, word):
    state = solve(client, solver_options=options)
    assert (state["status"], state["condition"], state["objective"]) == (
        "failed",
        word,
        None,
    ), state


def _current_figures(client):
    figures = {}
    for route in RESULTS:
        response = client.get(f"/api/results/{route}")
        assert response.status_code == 200, (route, response.text)
        assert "X-Results-State" not in response.headers
        figures[route] = response.json()
    return figures


def _workbook_run(client, *, stored=False):
    response = client.get(WORKBOOK, params={"views": "capex", "stored": stored})
    assert response.status_code == 200, response.text
    return response.headers["X-Workbook-Run-Id"]


@pytest.mark.parametrize("options, word", STOPS, ids=["time", "iterations"])
def test_a_stopped_solve_serves_the_earlier_run_after_rollback(
    client, install_network, tmp_projects_dir, row, session_ctx, options, word
):
    install_network(hub_network(solved=False, priced=True))
    save(client)
    job = _ok(client.post("/api/simulation/queue", json={"project_id": "Hub"}))
    job_id = job.get("id") or job["job"]["id"]
    done = wait_job(client, job_id)
    assert (done["status"], done["condition"]) == ("completed", "optimal"), done
    _ok(client.get("/api/projects/Hub"))
    earlier = judged(row)
    assert earlier.state == "current" and earlier.solved is not None
    figures = _current_figures(client)
    run_id = run_evidence.queue_run_id(job_id)
    assert _workbook_run(client) == run_id
    settings = session_ctx(client).solver_state["last_solve_settings"]
    assert settings

    _stop(client, options, word)
    assert _current_figures(client) == figures
    assert session_ctx(client).solver_state["last_solve_settings"] == settings

    _ok(client.put("/api/simulation/solver_config", json={"solver_options": {}}))
    save(client)
    after = judged(row)
    assert (after.state, after.solved) == ("current", earlier.solved)
    _ok(client.get("/api/projects/Hub"))
    assert _current_figures(client) == figures
    # Identify the stored export independently of the failed attempt's lifecycle.
    assert _workbook_run(client, stored=True) == run_id


@pytest.mark.parametrize("options, word", STOPS, ids=["time", "iterations"])
def test_a_first_stopped_solve_serves_no_figures(
    client, install_network, tmp_projects_dir, row, options, word
):
    install_network(hub_network(solved=False, priced=True))
    save(client)
    _stop(client, options, word)
    for route in RESULTS:
        response = client.get(f"/api/results/{route}")
        assert (response.status_code, response.content) == (204, b"")
        assert "X-Results-State" not in response.headers
    save(client)
    assert judged(row).state == "none"


@pytest.mark.parametrize("options, word", STOPS, ids=["time", "iterations"])
def test_a_stopped_solve_with_a_failed_rollback_withholds_results(
    client, hub, row, session_ctx, monkeypatch, caplog, options, word
):
    _current_figures(client)
    failure = "cannot restore the earlier dispatch"

    def broken_put_back(_watch):
        raise RuntimeError(failure)

    monkeypatch.setattr(partial_dispatch.Watch, "put_back", broken_put_back)
    state = solve(client, solver_options=options)
    assert f"Termination condition: {word}" in caplog.text
    assert (state["status"], state["condition"], state["objective"]) == (
        "failed",
        failure,
        None,
    ), state
    assert_results_withheld(client, session_ctx(client).network)
    save(client)
    after = judged(row)
    assert (after.state, after.reason, after.solved) == (
        "out_of_date",
        runs.PARTIAL,
        None,
    )
    assert refused(lambda: ce.run(hub, RUN))


@pytest.mark.parametrize("options, word", STOPS, ids=["time", "iterations"])
def test_changed_inputs_remain_out_of_date_after_a_stopped_solve(
    client, hub, row, options, word
):
    _current_figures(client)
    set_load(client, 45.0)
    _stop(client, options, word)
    _ok(client.put("/api/simulation/solver_config", json={"solver_options": {}}))
    save(client)
    after = judged(row)
    assert (after.state, after.reason) == ("out_of_date", runs.CHANGED)
    assert runs.CHANGED in refused(lambda: ce.run(hub, RUN))
    _ok(client.get("/api/projects/Hub"))
    for route in RESULTS:
        response = client.get(f"/api/results/{route}")
        assert (response.status_code, response.content) == (204, b"")
        assert response.headers["X-Results-State"] == "out_of_date"


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_queued_solve_leaves_the_saved_project_alone(
    client, hub, options, word
):
    _ok(client.put("/api/simulation/solver_config", json={"solver_options": options}))
    save(client)
    path = project_registry.project_dir(hub) / "network.nc"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    job = _ok(client.post("/api/simulation/queue", json={"project_id": "Hub"}))
    done = wait_job(client, job.get("id") or job["job"]["id"])
    assert (done["status"], done["condition"], done.get("objective")) == (
        "failed",
        word,
        None,
    ), done
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
