# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A save that would remove a project's stored results asks first.

An import unbinds the open network and its undo does not bind it again, so a save
under the project's own name used to drop `results_state.pkl` without a word."""

# ruff: noqa: F811 -- shared public harness fixtures
from __future__ import annotations

import pytest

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
    assert detail["results"] == ["other result tables"]


def test_the_yes_to_results_does_not_open_the_other_guards(client, folder):
    from services.pypsa_service import PyPSAService

    assert client.post("/api/network/reset").status_code == 200
    assert PyPSAService.get_active_context().network.buses.empty
    r = client.post(f"/api/projects/{NAME}", params={"replace_results": True})
    assert r.status_code == 409 and "empty network" in str(r.json()["detail"])
