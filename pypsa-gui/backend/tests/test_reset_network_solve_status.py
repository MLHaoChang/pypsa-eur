# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Results walk 2026-12-09: "New" (a fresh reset) must not hand the outgoing project's solve over.

`reset_network(carry="fresh")` cleared the result tables and the solve snapshot but kept the lifecycle
fields, so a new blank project said `completed / optimal / <objective> / <seconds>` and the Results page
header read "solved · 3.37 s" above "No results yet".
"""

from __future__ import annotations

from services.pypsa_service import PyPSAService


def _finished_solve(state) -> None:
    state.update(
        status="completed",
        condition="optimal",
        objective=49382975.2,
        solve_time=3.37,
        last_failure={"kind": "x"},
    )


def test_fresh_reset_clears_the_left_projects_solve_status():
    PyPSAService.reset_network()
    _finished_solve(PyPSAService.get_solver_state())

    PyPSAService.reset_network()  # carry="fresh": New, load, template, import
    state = PyPSAService.get_solver_state()

    assert state["status"] == "idle"
    assert state["condition"] is None
    assert state["objective"] is None
    assert state["solve_time"] is None
    assert state["last_failure"] is None


def test_same_reset_keeps_the_solve_status():
    PyPSAService.reset_network()
    _finished_solve(PyPSAService.get_solver_state())

    PyPSAService.reset_network(carry="same")  # undo: the same project, results kept
    state = PyPSAService.get_solver_state()

    assert state["status"] == "completed"
    assert state["objective"] == 49382975.2


def test_fresh_reset_keeps_the_lifecycle_of_a_running_solve():
    PyPSAService.reset_network()
    state = PyPSAService.get_solver_state()
    state.update(status="running", condition="optimal", objective=1.5, solve_time=2.0)

    PyPSAService.reset_network()  # fresh, while a worker still owns the lifecycle fields
    state = PyPSAService.get_solver_state()

    assert state["status"] == "running"
    assert state["condition"] == "optimal"
    assert state["objective"] == 1.5
    assert state["solve_time"] == 2.0
