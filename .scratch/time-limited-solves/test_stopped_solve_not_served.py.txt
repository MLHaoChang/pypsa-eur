# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures imported by name
"""The dispatch of an LP stopped by a limit is served by nothing (E8-10, T5).

An earlier good run is solved and saved first. The next solve really stops
(HiGHS, 1 microsecond) and has written its unfinished dispatch into the network.
"""

import hashlib

import pytest

from services import campus_electrical_service as ce
from services import project_registry
from services.provenance_graph import runs
from tests.test_saved_run_state import assert_results_withheld
from tests.test_saved_solve_gates import (  # noqa: F401 - fixtures
    RUN,
    _ok,
    hub,
    judged,
    refused,
    row,
    save,
    solve,
    wait_job,
)

STOPS = [({"time_limit": 1e-6}, "time_limit"),
         ({"simplex_iteration_limit": 3, "presolve": "off"}, "iteration_limit")]


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_solve_over_a_good_run_is_served_by_nothing(client, hub, row, session_ctx, options, word):
    assert client.get("/api/results/generators").status_code == 200
    state = solve(client, solver_options=options)
    assert (state["status"], state["condition"], state["objective"]) == ("failed", word, None), state
    assert_results_withheld(client, session_ctx(client).network)
    held = session_ctx(client).solver_state
    assert not held.get("last_solve_settings") and not held.get("adequacy_report")

    # Saved with the settings of the good run back, it still does not read as that run.
    _ok(client.put("/api/simulation/solver_config", json={"solver_options": {}}))
    save(client)
    assert judged(row).reason == runs.PARTIAL
    assert refused(lambda: ce.run(hub, RUN))
    _ok(client.get("/api/projects/Hub"))
    assert_results_withheld(client, session_ctx(client).network)


@pytest.mark.parametrize("options, word", STOPS)
def test_a_stopped_queued_solve_leaves_the_saved_project_alone(client, hub, options, word):
    _ok(client.put("/api/simulation/solver_config", json={"solver_options": options}))
    save(client)
    path = project_registry.project_dir(hub) / "network.nc"
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    job = _ok(client.post("/api/simulation/queue", json={"project_id": "Hub"}))
    done = wait_job(client, job.get("id") or job["job"]["id"])
    assert (done["status"], done["condition"], done.get("objective")) == ("failed", word, None), done
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
