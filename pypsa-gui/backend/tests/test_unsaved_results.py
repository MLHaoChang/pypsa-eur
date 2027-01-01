"""
Solver results are unsaved work, and the destructive-action guards must see them.

Three frontend guards (import replace, palette snapshot restore, Sidebar
destructive re-load) ask "is there unsaved work?" and all three answered it with
`undo_info()["depth"] > 0`. Undo depth is a PROXY: the stack is cleared on save,
so depth > 0 does imply unsaved edits — but the converse fails for any work that
never enters the stack, and solver results are exactly that. They are written
straight into the in-memory network and never pushed.

So solve → import silently destroyed the solve, with no prompt from any guard.

These tests assert the BEHAVIOUR (`unsaved` is true after a real solve) rather
than the mechanism, deliberately: the first design set the flag in the HTTP
middleware, which is wrong — the queue solves on a background thread with no
request at all, and even POST /run returns before the solve finishes. A test
written against the mechanism would have passed on that broken design.

See docs/superpowers/specs/2026-08-27-unsaved-results-visibility-design.md.
"""
from __future__ import annotations

from tests.conftest import build_network
from tests.test_solver_run_api import _run_and_join


def _undo_info(client) -> dict:
    r = client.get("/api/network/undo/info")
    assert r.status_code == 200, r.text
    return r.json()


def test_a_completed_solve_marks_the_project_unsaved(client, install_network, session_state):
    """The defect: results exist, nothing is saved, and depth cannot see it."""
    install_network(build_network())

    before = _undo_info(client)
    assert before["unsaved"] is False, "precondition: freshly installed network is clean"

    s = _run_and_join(client, session_state)
    assert s["status"] == "completed", f"status={s['status']} condition={s['condition']}"

    after = _undo_info(client)
    assert after["unsaved"] is True, (
        "a completed solve left results in memory that are not on disk, and "
        "`unsaved` did not report it — every destructive guard reads this field"
    )


def test_undo_depth_still_cannot_see_the_solve(client, install_network, session_state):
    """
    The sibling assertion, and the reason `unsaved` had to be a NEW field rather
    than a redefinition of `depth`.

    `depth` answers "how many undoable edits since the last save" and StatusBar
    renders it as "N unsaved edits". A solve is not an undoable edit — pushing
    one would mean netcdf blobs against a 500 MB cap, evicting real history — so
    depth is RIGHT to stay 0 here. Two questions, two fields.
    """
    install_network(build_network())
    _run_and_join(client, session_state)

    info = _undo_info(client)
    assert info["depth"] == 0, "a solve must not push an undo entry"
    assert info["unsaved"] is True


def test_saving_clears_the_unsaved_flag(client, install_network, session_state, tmp_path):
    """Clear iff the operation leaves memory equal to disk. Save does."""
    install_network(build_network())
    _run_and_join(client, session_state)
    assert _undo_info(client)["unsaved"] is True

    r = client.post("/api/projects/solve-dirty-probe")
    assert r.status_code in (200, 201), r.text

    assert _undo_info(client)["unsaved"] is False, (
        "save wrote memory to disk, so nothing is unsaved any more"
    )


# A save that keeps the undo steps (autosave, and the save before a project is left).


def _edit(client, bus):
    assert client.post("/api/network/buses", json={"name": bus, "v_nom": 110.0}).status_code < 300


def _autosave(client):
    r = client.post("/api/projects/autosave-probe", params={"clear_undo": False})
    assert r.status_code < 300, r.text


def _state(client):
    info = _undo_info(client)
    return info["unsaved"], info["in_file"]


def test_an_autosave_puts_the_work_in_the_file_and_keeps_the_undo_steps(client, install_network):
    install_network(build_network())
    _edit(client, "one")
    assert _state(client) == (True, False)

    _autosave(client)
    assert _state(client) == (True, True)
    assert _undo_info(client)["depth"] > 0

    _edit(client, "two")
    assert _state(client) == (True, False)


def test_an_undo_after_an_autosave_is_unsaved_work(client, install_network):
    """The stack is empty again, but the file still holds the undone edit."""
    install_network(build_network())
    _edit(client, "one")
    _autosave(client)
    assert client.post("/api/network/undo").status_code == 200

    assert _undo_info(client)["depth"] == 0
    assert _state(client) == (True, False)

    _autosave(client)
    assert _state(client)[1] is True
    assert client.post("/api/projects/autosave-probe").status_code < 300
    assert _state(client) == (False, True)


def test_results_after_or_during_an_autosave_are_not_in_the_file(client, install_network, session_ctx):
    from services import dirty_state

    install_network(build_network())
    _autosave(client)
    dirty_state.mark_dirty(session_ctx(client))
    assert _state(client) == (True, False)

    with dirty_state.keeping_undo(session_ctx(client)):
        dirty_state.mark_dirty(session_ctx(client))
    assert _state(client) == (True, False)


def test_a_failed_autosave_changes_nothing_that_is_said(client, install_network, session_ctx):
    import pytest
    from services import dirty_state

    install_network(build_network())
    _autosave(client)
    _edit(client, "one")
    with pytest.raises(RuntimeError), dirty_state.keeping_undo(session_ctx(client)):
        raise RuntimeError
    assert _state(client) == (True, False)


def test_a_copy_does_not_put_the_work_in_the_open_projects_file(client, install_network):
    install_network(build_network())
    _autosave(client)
    _edit(client, "one")
    r = client.post("/api/projects/copy-probe", params={"clear_undo": False})
    assert r.status_code < 300, r.text
    assert _state(client) == (True, False)
