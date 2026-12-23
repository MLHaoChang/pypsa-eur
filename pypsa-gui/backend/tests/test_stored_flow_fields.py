# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The load flow's stored fields are read by their form: another form reads as not recorded."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pytest

from services.pypsa_service import PyPSAService
from services.results import stored_flow
from services.run_grid_pf import (
    AC_PF_FAILED,
    INTERNAL_ERROR,
    failure_reason,
    flow_error,
    flow_failed,
)
from tests.test_ac_pf_honest_hours import _two_buses
from tests.test_project_flow import site  # noqa: F401  (fixture)
from tests.test_run_separability import _wait_idle

UNNAMED = {"failed": INTERNAL_ERROR, "failed_internally": True}
NOTES = {
    "unserved": {"hours": 1, "peak_mw": 20.5, "carried_mw": 0},
    "no_balance": 2,
    "above_rating": [{"generator": "g", "hours": 1, "worst_mw": 16.0, "limit_mw": 15}],
    "balancing": [{"generator": "g", "max_mw": -1.5}],
    "without_generator": [{"bus": "b", "buses": 2, "max_mw": None}],
    "single_buses": ["w"],
}


def _flow_state():
    """The solver state of the open project that has the AC flow."""
    states = [c.solver_state for c in PyPSAService._contexts.values()]
    (state,) = [s for s in states if s.get("ac_pf_results") is not None]
    return state


def _odd():
    """Values of a form that the flow never writes."""
    return [
        pytest.param(v, id=str(i))
        for i, v in enumerate(
            [
                float("nan"),
                float("inf"),
                -float("inf"),
                "\ud800",
                b"x",
                np.array([1, 2]),
                pd.DataFrame({"a": [1]}),
                {},
                [],
                ["x"],
                {"a": object},
                True,
            ]
        )
    ]


@pytest.mark.parametrize("value", _odd())
def test_a_stored_value_it_cannot_read_leaves_every_view_answering(client, site, value):
    site(_two_buses([60, 60, 60, 60], 4), name="stored")
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait_idle(client)["status"] == "completed"
    assert client.post("/api/simulation/run_ac_pf").status_code == 200
    assert _wait_idle(client)["status"] == "completed"
    state = _flow_state()
    rows = copy.deepcopy(state["ac_pf_convergence_list"])
    # What the flow itself wrote passes unchanged, a count of 0 included.
    own = client.get("/api/results/ac_pf/status").json()
    assert own["notes"] == state["ac_pf_notes"] and own["notes"]["no_balance"] == 0
    assert own["converged_list"] == rows

    state.update(
        ac_pf_notes=value,
        ac_pf_error=value,
        ac_pf_convergence_list=[
            {
                "snapshot": value,
                "period": value,
                "ok": value if value is not True else 1,
            },
            *rows[1:],
        ],
    )
    status = client.get("/api/results/ac_pf/status")
    assert status.status_code == 200
    assert status.json()["notes"] is None
    assert status.json()["known_converged_count"] == 3
    first = status.json()["converged_list"][0]
    assert first == {"snapshot": None, "period": None, "ok": None}
    for view in ("losses", "emissions"):
        got = client.get(f"/api/results/{view}?source=ac_pf")
        assert got.status_code == 200, view
        assert got.json()["hours"] == {
            "total": 4,
            "solved": 3,
            "left_out": [{"snapshot": None, "period": None}],
        }
    assert client.get("/api/results/loadflow-view?source=ac_pf").status_code == 200

    state.update(ac_pf_convergence_list=value)
    assert client.get("/api/results/ac_pf/status").status_code == 200
    assert client.get("/api/results/losses?source=ac_pf").status_code == 200

    state.update(ac_pf_results=None)
    status = client.get("/api/results/ac_pf/status").json()
    assert status == (
        {"available": False} | (UNNAMED if isinstance(value, str) else {})
    )
    assert client.get("/api/results/loadflow-view?source=ac_pf").status_code == 200


@pytest.mark.parametrize("value", _odd())
def test_a_reason_it_cannot_read_is_no_reason(value):
    state = {"kind": "ac_pf", "condition": "optimal", "ac_pf_error": value}
    failed = isinstance(value, str)
    assert failure_reason(state) == (INTERNAL_ERROR if failed else None)
    assert flow_failed(state) is failed


@pytest.mark.parametrize(
    "stored", [flow_error(RuntimeError("bus \udce9 has no voltage")), "bus \udce9"]
)
def test_a_text_that_cannot_be_written_is_still_a_failure(stored):
    readable = "\udce9" not in stored
    why = "bus \\udce9 has no voltage" if readable else INTERNAL_ERROR
    state = {"kind": "ac_pf", "condition": "optimal", "ac_pf_error": stored}
    assert flow_failed(state) is True
    assert failure_reason(state) == why
    assert failure_reason({"condition": f"{AC_PF_FAILED}{stored}"}) == why


def test_a_long_reason_is_cut():
    assert failure_reason({"ac_pf_error": "x" * 900}) == "x" * 500
    assert (
        failure_reason({"condition": "optimal; ac_pf_failed: " + "y" * 900})
        == "y" * 500
    )


def test_the_flows_own_notes_pass_unchanged():
    assert stored_flow.notes(NOTES) == NOTES
    assert stored_flow.notes({**NOTES, "unserved": None}) == {**NOTES, "unserved": None}
    assert stored_flow.notes({**NOTES, "more": object()}) == NOTES


@pytest.mark.parametrize("key", list(NOTES))
def test_notes_that_lack_a_field_are_no_notes(key):
    assert stored_flow.notes({k: v for k, v in NOTES.items() if k != key}) is None


@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("unserved", "peak_mw"),
        ("above_rating", "limit_mw"),
        ("balancing", "max_mw"),
        ("without_generator", "buses"),
        ("without_generator", "max_mw"),
    ],
)
@pytest.mark.parametrize("value", [float("nan"), "3", True, "gone"])
def test_notes_with_one_wrong_field_are_no_notes(key, field, value):
    notes = copy.deepcopy(NOTES)
    record = notes[key] if key == "unserved" else notes[key][0]
    if value == "gone":
        del record[field]
    else:
        record[field] = value
    assert stored_flow.notes(notes) is None


def test_only_the_power_of_a_part_may_be_missing():
    notes = copy.deepcopy(NOTES)
    notes["balancing"][0]["max_mw"] = None
    assert stored_flow.notes(notes) is None
    assert stored_flow.notes({**NOTES, "no_balance": -1}) is None
    assert stored_flow.notes({**NOTES, "single_buses": ["w", 1]}) is None
    assert stored_flow.notes({**NOTES, "balancing": [[]]}) is None
    assert stored_flow.notes({**NOTES, "balancing": [5]}) is None


@pytest.mark.parametrize(
    ("value", "want"),
    [
        (2030, 2030),
        (2030.5, 2030.5),
        ("2030", "2030"),
        (True, None),
        (1e16, None),
        ("", None),
    ],
)
def test_a_period_is_a_number_or_a_text(value, want):
    got = stored_flow.label(value)
    assert got == want and type(got) is type(want)


def test_the_old_map_keeps_what_it_can_read():
    stored = {"a": True, "b": False, "c": None, "d": 1, 5: True, "\ud800": True}
    want = {"a": True, "b": False, "c": None, "d": None}
    assert stored_flow.convergence_map(stored) == want
    assert stored_flow.convergence_map(["a"]) == {}


def test_a_row_keeps_its_place():
    row = {"snapshot": "a", "period": 2030, "ok": True}
    empty = {"snapshot": None, "period": None, "ok": None}
    assert stored_flow.rows([row, "x", {**row, "more": 1}]) == [row, empty, row]
    assert stored_flow.rows({"a": 1}) == []
