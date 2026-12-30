# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A save that would remove a project's stored results asks first.

An import unbinds the open network and its undo does not bind it again, so a save
under the project's own name used to drop `results_state.pkl` without a word."""

# ruff: noqa: F811 -- shared public harness fixtures
from __future__ import annotations

import types

import pytest

from tests.test_chat_tools_b3_solver_timeseries import colleague  # noqa: F401
from tests.test_results_after_a_swap import _get, _import, _solved, _solved_project

NAME = "kept"


def _files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}


@pytest.fixture
def folder(
    client,
    install_network,
    session_state,
    tmp_projects_dir,
    tmp_path,
    project_storage_dir,
):
    """The folder of a solved, saved project whose network was replaced by an import and undone."""
    _solved_project(client, install_network, session_state, NAME)
    assert client.post(f"/api/projects/{NAME}").status_code == 200
    folder = project_storage_dir(NAME)
    assert (folder / "results_state.pkl").exists()
    _import(client, _solved(20.0), tmp_path)
    assert client.post("/api/network/undo").json()["undone"] is True
    return folder


@pytest.mark.parametrize("params", [{}, {"rebind": True}, {"expect": NAME}])
def test_the_save_is_refused_and_writes_nothing(client, folder, params):
    before = _files(folder)
    r = client.post(f"/api/projects/{NAME}", params=params)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error_kind"] == "stored_results_replaced"
    assert {"lost load", "adequacy", "reserve margin", "solve settings"} <= set(
        detail["results"]
    )
    assert "other result tables" not in detail["results"]
    assert all(word in detail["message"] for word in detail["results"])
    assert _files(folder) == before
    assert client.get(f"/api/projects/{NAME}").status_code == 200
    assert _get(client, "lost_load")["total_mwh"] == 1.0


@pytest.mark.parametrize("params", [{"replace_results": True}, {"force": True}])
def test_after_a_yes_the_save_goes_through(client, folder, params):
    assert client.post(f"/api/projects/{NAME}", params=params).status_code == 200
    assert not (folder / "results_state.pkl").exists()
    assert (
        client.post(f"/api/projects/{NAME}").status_code == 200
    )  # now the open project: no question


def test_a_network_with_results_of_its_own_is_not_asked(client, folder, session_state):
    session_state(client).update(last_solve_settings={"voll_eur_per_mwh": 1.0})
    assert client.post(f"/api/projects/{NAME}").status_code == 200


def test_the_open_project_may_drop_its_own(
    client, install_network, session_state, tmp_projects_dir
):
    """A new solve or study clears the tables of the last one; that save asks nothing."""
    from services.project_context import cleared_result_state

    _solved_project(client, install_network, session_state, NAME)
    assert client.post(f"/api/projects/{NAME}").status_code == 200
    session_state(client).update(cleared_result_state())
    assert (
        client.post(f"/api/projects/{NAME}", params={"expect": NAME}).status_code == 200
    )


def test_a_project_without_stored_results_is_not_asked(client, folder):
    (folder / "results_state.pkl").unlink()
    assert client.post(f"/api/projects/{NAME}").status_code == 200


def test_a_file_that_cannot_be_read_is_not_dropped_either(client, folder):
    (folder / "results_state.pkl").write_bytes(b"no pickle")
    detail = client.post(f"/api/projects/{NAME}").json()["detail"]
    assert detail["results"] == ["stored results"]
    assert "does not have. Saving" in detail["message"]


def test_no_other_save_comes_between_the_question_and_the_files(
    client, folder, monkeypatch
):
    """The question, the network and the results are one step: another tab's save of
    this project waits, so neither its results are removed nor two saves mixed."""
    from concurrent.futures import ThreadPoolExecutor

    from fastapi import HTTPException

    from routers import projects

    seen = {}

    def other_tab(step):
        def save():
            try:
                with projects._one_save_at_a_time(folder, timeout=0.05):
                    return "ran"
            except HTTPException as exc:
                return exc.detail["error_kind"]

        with ThreadPoolExecutor(1) as pool:
            seen[step] = pool.submit(save).result()

    check, write = projects._check_save_allowed, projects._atomic_write_with

    def _check(*a, **kw):
        other_tab("question")
        return check(*a, **kw)

    def _write(path, *a):
        other_tab(path.name)
        return write(path, *a)

    monkeypatch.setattr(projects, "_check_save_allowed", _check)
    monkeypatch.setattr(projects, "_atomic_write_with", _write)
    r = client.post(f"/api/projects/{NAME}", params={"replace_results": True})
    assert r.status_code == 200
    busy = "project_metadata_busy"
    assert seen["question"] == seen["network.nc"] == busy
    other_tab("after")
    assert seen["after"] == "ran"


def test_the_results_file_is_written_in_the_same_step(
    client, folder, session_state, monkeypatch
):
    from routers import projects

    session_state(client).update(last_solve_settings={"voll_eur_per_mwh": 1.0})
    held = []
    write = projects._atomic_write_with

    def _write(path, *a):
        lock = projects._SAVE_LOCKS[str(folder.resolve())]
        held.append((path.name, lock._is_owned()))
        return write(path, *a)

    monkeypatch.setattr(projects, "_atomic_write_with", _write)
    assert client.post(f"/api/projects/{NAME}").status_code == 200
    assert ("results_state.pkl", True) in held


def test_a_failed_write_leaves_the_earlier_pair(
    client, folder, session_state, monkeypatch
):
    from routers import projects

    session_state(client).update(last_solve_settings={"voll_eur_per_mwh": 1.0})
    before = _files(folder)
    pathlike = type(folder)
    write_bytes = pathlike.write_bytes

    def _full(self, data):
        if "results_state" in self.name:
            raise OSError("disk full")
        return write_bytes(self, data)

    monkeypatch.setattr(pathlike, "write_bytes", _full)
    with pytest.raises(OSError, match="disk full"):
        client.post(f"/api/projects/{NAME}")
    monkeypatch.undo()
    assert _files(folder) == before
    with projects._one_save_at_a_time(folder, timeout=0):
        pass  # released
    assert str(folder.resolve()) not in projects._SAVE_LOCKS


def test_a_network_that_cannot_be_written_leaves_the_earlier_results(
    client, folder, session_state, monkeypatch
):
    from services.pypsa_service import PyPSAService

    session_state(client).update(last_solve_settings={"voll_eur_per_mwh": 1.0})
    before = _files(folder)

    def _fail(n, path):
        raise OSError("disk full")

    monkeypatch.setattr(PyPSAService, "export_network_to_netcdf", _fail)
    with pytest.raises(OSError, match="disk full"):
        client.post(f"/api/projects/{NAME}")
    assert _files(folder) == before


def test_a_request_waits_only_briefly_for_another_save(client, folder, monkeypatch):
    from routers import projects

    waits = []
    real = projects._one_save_at_a_time

    def _seen(dest, *, timeout):
        waits.append(timeout)
        return real(dest, timeout=timeout)

    monkeypatch.setattr(projects, "_one_save_at_a_time", _seen)
    client.post(f"/api/projects/{NAME}")
    assert waits == [5]


def test_an_eviction_waits_for_the_other_save(
    client, install_network, session_state, tmp_projects_dir, session_ctx, monkeypatch
):
    """Its context is already detached: giving up would lose the network."""
    from routers import projects
    from services.pypsa_service import PyPSAService

    _solved_project(client, install_network, session_state, NAME)
    assert client.post(f"/api/projects/{NAME}").status_code == 200
    waits = []
    real = projects._one_save_at_a_time

    def _seen(dest, *, timeout):
        waits.append(timeout)
        return real(dest, timeout=timeout)

    monkeypatch.setattr(projects, "_one_save_at_a_time", _seen)
    assert PyPSAService._save_evicted_ctx("victim", session_ctx(client))
    assert waits == [-1]


def test_someone_without_access_learns_nothing(client, folder, other_org_client):
    r = other_org_client.post(f"/api/projects/{NAME}", params={"expect": NAME})
    assert "stored" not in r.text


@pytest.fixture
def acting_user(client, _auth_db, bound_ctx):
    """The signed-in user and their open network, as a chat turn binds them."""
    from services import chat_tools

    user_id = client.get("/api/auth/me").json()["id"]
    token = chat_tools._ACTING_USER_ID.set(str(user_id))
    with bound_ctx(client):
        yield
    chat_tools._ACTING_USER_ID.reset(token)


def _card(args, monkeypatch, decide=None):
    """The confirmation card of a `save_project` call, and whether it ran."""
    from harness import approvals, confirm

    pc = types.SimpleNamespace(token="t")
    session = types.SimpleNamespace(
        issue_confirmation=lambda **kw: pc,
        wait_for_decision=lambda token: decide() if decide else "approve",
    )
    for name in ("asked", "decided"):
        monkeypatch.setattr(approvals, name, lambda *a, **kw: True)
    monkeypatch.setattr(approvals, "links", lambda *a, **kw: None)
    monkeypatch.setattr("services.run_envelope.admit", lambda *a, **kw: None)
    monkeypatch.setattr("harness.attention.confirmation", lambda *a, **kw: None)
    gate = confirm._confirm_destructive_tool(
        session,
        tool_use_id="u",
        tool_name="save_project",
        args=args,
        tier="destructive",
        tool_results_collector=[],
    )
    events = []
    while True:
        try:
            events.append(next(gate))
        except StopIteration as stop:
            return events[0][1], stop.value


@pytest.mark.parametrize("params", [{"replace_results": True}, {"force": True}])
def test_the_assistants_card_names_what_goes(folder, acting_user, monkeypatch, params):
    card, ran = _card({"name": NAME, **params}, monkeypatch)
    assert {"lost load", "adequacy"} <= set(card["results_dropped"]) and ran


def test_a_card_without_the_yes_names_nothing(folder, acting_user, monkeypatch):
    card, _ = _card({"name": NAME}, monkeypatch)
    assert "results_dropped" not in card


def test_the_card_tells_a_stranger_nothing(
    folder, acting_user, second_identity, monkeypatch
):
    from services import chat_tools

    token = chat_tools._ACTING_USER_ID.set(str(second_identity["user_id"]))
    try:
        card, _ = _card({"name": NAME, "replace_results": True}, monkeypatch)
    finally:
        chat_tools._ACTING_USER_ID.reset(token)
    assert "results_dropped" not in card


def test_the_card_tells_a_colleague_without_access_nothing(
    folder, acting_user, colleague, _auth_db, monkeypatch
):
    from db.models import OrgMembership
    from services import chat_tools

    with _auth_db[1]() as db:
        db.query(OrgMembership).filter_by(user_id=colleague).update({"role": "member"})
        db.commit()
    token = chat_tools._ACTING_USER_ID.set(str(colleague))
    try:
        card, _ = _card({"name": NAME, "replace_results": True}, monkeypatch)
    finally:
        chat_tools._ACTING_USER_ID.reset(token)
    assert "results_dropped" not in card


def test_the_card_of_the_open_projects_own_save_names_nothing(
    client,
    install_network,
    session_state,
    tmp_projects_dir,
    request,
    monkeypatch,
):
    from services.project_context import cleared_result_state

    _solved_project(client, install_network, session_state, NAME)
    assert client.post(f"/api/projects/{NAME}").status_code == 200
    session_state(client).update(cleared_result_state())
    request.getfixturevalue("acting_user")  # binds the network open now
    card, _ = _card({"name": NAME, "replace_results": True}, monkeypatch)
    assert "results_dropped" not in card


def test_an_approval_does_not_cover_results_stored_since(
    folder, acting_user, monkeypatch
):
    path = folder / "results_state.pkl"
    stored = path.read_bytes()
    path.unlink()
    card, ran = _card(
        {"name": NAME, "replace_results": True},
        monkeypatch,
        decide=lambda: path.write_bytes(stored) and "approve",
    )
    assert "results_dropped" not in card and not ran


def test_the_yes_to_results_does_not_open_the_other_guards(client, folder):
    from services.pypsa_service import PyPSAService

    assert client.post("/api/network/reset").status_code == 200
    assert PyPSAService.get_active_context().network.buses.empty
    r = client.post(f"/api/projects/{NAME}", params={"replace_results": True})
    assert r.status_code == 409 and "empty network" in str(r.json()["detail"])
