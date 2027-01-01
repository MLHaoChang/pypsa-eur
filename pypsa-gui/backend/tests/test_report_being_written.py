# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The shared report activity answer exposes only a project-local boolean."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event, Lock
from uuid import UUID

import pytest
from pydantic import ValidationError

from db.models import Project, User
from routers import report_jobs
from services import project_registry
from services.reports import report_job
from tests import test_report_job as report_fixtures
from tests import test_viewer_role_gate as fixtures
from tests.test_report_job_http import (
    _Holding,
    _install_provider,
    _poll,
    _script,
    _store_eh_report,
)
from tests.test_viewer_role_gate import _grant, _member, _org_of

as_user = fixtures.as_user
evidence = report_fixtures.evidence
baseline = fixtures.baseline
helpers_state = fixtures.helpers_state
world = fixtures.world


def endpoints(name):
    return f"/api/projects/{name}/reports/generate"


def writing(client, name, expected):
    response = client.get(f"{endpoints(name)}/in-use")
    assert response.status_code == 200, response.text
    assert response.json() == {"writing": expected}
    assert response.headers["cache-control"] == "no-store"


def test_idle_project_has_no_active_report(client, api_project):
    name = api_project("Report activity example")
    writing(client, name, False)
    response = client.get(f"{endpoints(name)}/status")
    assert (response.status_code, response.content) == (204, b"")


def test_report_activity_schema_refuses_additional_fields(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200, response.text
    schema = response.json()["components"]["schemas"]["ReportActivity"]
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {"writing"}
    with pytest.raises(ValidationError, match="extra_forbidden"):
        report_jobs.ReportActivity.model_validate(
            {"writing": True, "report_id": "example"}
        )


class PausedProvider(_Holding):
    def __init__(self, release, entered):
        super().__init__(_script(), release)
        self.entered = entered

    def stream(self, request):
        self.entered.set()
        yield from super().stream(request)


@contextmanager
def running_report(client, name, session_state, monkeypatch):
    _store_eh_report(session_state(client))
    release, entered = Event(), Event()
    _install_provider(monkeypatch, PausedProvider(release, entered))
    started = client.post(endpoints(name), json={"title": "Example report"})
    assert started.status_code == 200, started.text
    try:
        report_id = started.json()["report_id"]
        assert started.json() == {"status": "running", "report_id": report_id}
        assert entered.wait(timeout=10), "the scripted provider was not reached"
        yield report_id
    finally:
        release.set()
        _poll(client, name)


def status(client, name):
    response = client.get(f"{endpoints(name)}/status")
    return response.status_code, response.content


@pytest.mark.parametrize("outcome", ["done", "failed", "aborted"])
def test_members_see_activity_during_a_job_and_false_at_every_terminal_outcome(
    client,
    world,
    as_user,
    session_state,
    monkeypatch,
    outcome,
):
    name = world["project"]
    readers = [client, as_user(world["editor"]), as_user(world["viewer"])]
    for reader in readers[1:]:
        activated = reader.post(f"/api/projects/{name}/activate")
        assert activated.status_code == 200, activated.text
    if outcome == "failed":

        def fail_save(*_args, **_kwargs):
            raise OSError("Example report write failed")

        monkeypatch.setattr(report_job.store, "create_report", fail_save)
    with running_report(client, name, session_state, monkeypatch) as report_id:
        old_statuses = [status(reader, name) for reader in readers]
        assert old_statuses[0][0] == 200 and report_id.encode() in old_statuses[0][1]
        for reader in readers:
            writing(reader, name, True)
        # This records the existing status behavior and does not approve it.
        assert [status(reader, name) for reader in readers] == old_statuses
        if outcome == "aborted":
            stopped = client.post(f"{endpoints(name)}/abort")
            assert stopped.status_code == 200, stopped.text
            assert stopped.content == b'{"status":"running","aborting":true}'

    terminal = client.get(f"{endpoints(name)}/status")
    assert terminal.status_code == 200 and terminal.json()["status"] == outcome
    if outcome == "failed":
        assert terminal.json()["error"] == "Example report write failed"
    for reader in readers:
        writing(reader, name, False)
    assert status(client, name) == (terminal.status_code, terminal.content)
    if outcome == "aborted":
        stopped = client.post(f"{endpoints(name)}/abort")
        assert (
            stopped.status_code == 200
            and stopped.content == b'{"status":"aborted","aborting":false}'
        )


def test_unauthorized_activity_matches_the_native_status_denial(
    client,
    world,
    as_user,
    anon_client,
    other_org_client,
    session_state,
    monkeypatch,
):
    name = world["project"]
    outside_project = as_user(_member(world["session_local"], _org_of(world)))
    with running_report(client, name, session_state, monkeypatch):
        for blocked in (outside_project, other_org_client, anon_client):
            native = status(blocked, name)
            refused = blocked.get(f"{endpoints(name)}/in-use")
            assert native[0] in {401, 404}
            assert (refused.status_code, refused.content) == native


def test_other_projects_and_a_scenario_read_false_during_an_active_report(
    client,
    world,
    as_user,
    session_state,
    monkeypatch,
    seeded_identity,
    evidence,
):
    root, shared_editor = world["project"], world["editor"]
    with world["session_local"]() as db:
        owner = db.get(User, seeded_identity["user_id"])
        base = db.get(Project, UUID(root))
        scenario = project_registry.create_scenario(
            db, owner, base, "Scenario report example"
        )
        other_project = project_registry.create_root(
            db, owner, "Another report example"
        )
        other, other_id = other_project.name, other_project.id
        other_directory = project_registry.ensure_project_dir(other_project)
        assert project_registry.project_dir(scenario) != project_registry.project_dir(
            base
        )
        scenario = scenario.id
    only_other = _member(world["session_local"], _org_of(world))
    for editor in (shared_editor, only_other):
        _grant(
            world["session_local"],
            other_id,
            editor,
            "editor",
            by=seeded_identity["user_id"],
        )
    editor, exclusive_member = as_user(shared_editor), as_user(only_other)
    with running_report(client, root, session_state, monkeypatch):
        writing(editor, root, True)
        writing(editor, other, False)
        writing(exclusive_member, other, False)
        writing(editor, scenario, False)
        writing(client, scenario, False)

    # Occupy the same native slot from the other directory without switching
    # the HTTP caller away from the root whose results they will report on.
    state = {}
    release, entered = Event(), Event()
    report_job.start_report_job(
        project_name=other,
        project_dir=other_directory,
        evidence=evidence,
        figure_pngs={},
        profile=report_fixtures._PROFILE,
        provider=PausedProvider(release, entered),
        language="en",
        sections=["executive_summary", "fmea_top"],
        lock=Lock(),
        state=state,
    )
    thread = state["report_job"]["thread"]
    try:
        assert entered.wait(timeout=10), "the other project's provider was not reached"
        writing(client, root, False)
        busy = client.post(endpoints(root), json={"title": "Another example report"})
        assert busy.status_code == 409, busy.text
        assert busy.text == (
            '{"detail":{"error_kind":"report_job_in_flight","message":'
            '"A report is already being generated — wait for it to finish or abort it."}}'
        )
    finally:
        release.set()
        thread.join(timeout=10)
        assert not thread.is_alive()


def test_activity_does_not_wait_for_the_solver_lock(
    client, world, session_ctx, session_state, monkeypatch
):
    name = world["project"]
    lock = session_ctx(client).solver_state_lock
    with (
        running_report(client, name, session_state, monkeypatch),
        ThreadPoolExecutor(max_workers=1) as executor,
    ):
        with lock:
            future = executor.submit(writing, client, name, True)
            future.result(timeout=5)


def test_restart_marker_is_not_activity_and_the_read_leaves_it_intact(client, world):
    name = world["project"]
    token = report_job._write_job_marker(
        world["path"],
        {"report_id": "a" * 16, "mode": "generate", "started_at": 1},
    )
    assert token is not None
    marker = report_job._marker_path(world["path"])
    saved = marker.read_bytes(), marker.stat().st_mtime_ns
    before = status(client, name)
    assert before[0] == 409 and b"report_interrupted" in before[1]
    writing(client, name, False)
    assert (marker.read_bytes(), marker.stat().st_mtime_ns) == saved
    assert status(client, name) == before
