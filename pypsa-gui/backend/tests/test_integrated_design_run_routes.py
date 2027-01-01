# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Starting, watching and stopping an integrated design over HTTP, with a stand-in for what computes it."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import json
import threading
import time
import uuid

import pytest

from services import solve_queue, study_chain
from services.integrated_design import contracts as C
from services.integrated_design import job, run
from services.integrated_design import store as S
from tests.test_asset_health_foreign_lock import (  # noqa: F401
    _is_lock_refusal,
    same_org_other_user,
)
from tests.test_integrated_design_store import RESULT
from tests import test_viewer_role_gate as gate
from tests.test_viewer_role_gate import _disk, as_user, baseline, world  # noqa: F401


class StandIn:
    """Walks through the steps; in the second it says how far it is and waits until it may go on."""

    def __init__(self):
        self.there, self.go, self.goals = threading.Event(), threading.Event(), []

    def __call__(self, taken, folder, goal, at):
        self.goals.append(goal)
        at.begin("baseline")
        at.begin("upgrade")
        at.progress(3, 70)
        self.there.set()
        while not self.go.wait(0.02):
            at.check()
        at.begin("compliance")
        return job.Finished(RESULT)


@pytest.fixture
def engine(monkeypatch):
    solve_queue.solve_queue.reset_for_tests()
    standing = StandIn()
    monkeypatch.setattr(run, "ENGINE", standing)
    # What the real one needs of a project has its own tests (``test_integrated_design_start_check``).
    monkeypatch.setattr(run.engine, "missing", lambda *_: [])
    yield standing
    standing.go.set()
    solve_queue.solve_queue.reset_for_tests()


@pytest.fixture
def paused(engine):
    q = solve_queue.solve_queue
    q.pause()
    yield q
    q.reset_for_tests()
    q.resume()


def url(name, tail=""):
    return f"/api/projects/{name}/integrated-design/run{tail}"


def refusal(r):
    return r.status_code, r.json()["detail"]["error_kind"]


def states(body):
    return [x["state"] for x in body["steps"]]


def ended(job_id):
    until = time.monotonic() + 60
    while time.monotonic() < until:
        got = solve_queue.solve_queue.get_job(uuid.UUID(job_id))
        if got["status"] not in ("queued", "running"):
            return got
        time.sleep(0.02)
    raise AssertionError("the run did not end")


def test_a_run_is_started_watched_and_stored(client, api_project, engine):
    name = api_project("id-run")
    before = client.get(url(name)).json()
    assert (before["state"], states(before)) == (run.IDLE, ["waiting"] * 3)
    r = client.post(url(name))
    assert r.status_code == 202, r.text
    assert engine.there.wait(60)
    now = client.get(url(name)).json()
    assert (now["state"], now["sets_done"], now["sets"]) == (run.RUNNING, 3, 70)
    assert states(now) == ["done", "running", "waiting"]
    assert refusal(client.post(url(name))) == (409, run.BUSY)
    engine.go.set()
    ended(now["job_id"])
    after = client.get(url(name)).json()
    assert (after["state"], after["job_id"], after["reason"]) == (run.IDLE, None, None)
    # Nothing the run read from the project reads as changed: it was open, and as saved.
    assert client.get(url(name)[:-4]).json()["because"] == []


def test_a_stopped_run_says_so_and_a_new_one_can_start(client, api_project, engine):
    name = api_project("id-stop")
    first = client.post(url(name)).json()
    assert engine.there.wait(60)
    first = client.get(url(name)).json()["job_id"]
    assert client.post(url(name, "/abort")).status_code == 200
    ended(first)
    got = client.get(url(name)).json()
    assert (got["state"], got["reason"]) == (run.STOPPED, job.STOPPED)
    assert states(got) == ["failed", "failed", "waiting"]
    assert refusal(client.post(url(name, "/abort"))) == (409, run.NOT_RUNNING)
    engine.go.set()
    again = client.post(url(name))
    assert again.status_code == 202
    if at := again.json()["job_id"]:
        ended(at)
    assert client.get(url(name)).json()["state"] == run.IDLE


def test_a_run_that_waits_in_the_queue_can_be_stopped(client, api_project, paused):
    name = api_project("id-wait")
    got = client.post(url(name)).json()
    assert (got["state"], states(got)) == (run.QUEUED, ["waiting"] * 3)
    assert got["started_at"] is got["ended_in"] is None
    got = client.post(url(name, "/abort")).json()
    assert (got["state"], got["reason"]) == (run.STOPPED, job.STOPPED)
    assert (got["ended_in"], states(got)) == ("baseline", ["failed", "waiting", "waiting"])  # fmt: skip


@pytest.mark.parametrize("bulk", [False, True])
def test_a_stop_in_the_queues_own_list_reads_like_one_on_the_page(
    client, api_project, paused, bulk
):
    name, other = api_project("id-list"), api_project("id-list-other")
    at = client.post(url(name)).json()["job_id"]
    tail = "cancel_queued" if bulk else f"{at}/abort"
    assert client.post(f"/api/simulation/queue/{tail}").status_code == 200
    got = client.get(url(name)).json()
    assert (got["state"], got["reason"]) == (run.STOPPED, job.STOPPED)
    assert got["ended_in"] == "baseline"
    assert client.get(url(other)).json()["state"] == run.IDLE


def test_a_stop_in_the_list_replaces_how_the_run_before_it_ended(
    client, api_project, paused, project_storage_dir
):
    name = api_project("id-list-old")
    S.mark_attempt(project_storage_dir(name), "upgrade", "failed", reason="old")
    at = client.post(url(name)).json()["job_id"]
    client.post(f"/api/simulation/queue/{at}/abort")
    got = client.get(url(name)).json()
    assert (got["ended_in"], got["reason"]) == ("baseline", job.STOPPED)


def test_a_late_note_of_a_stop_leaves_the_run_after_it_alone(
    client, api_project, paused
):
    name = api_project("id-late")
    first = uuid.UUID(client.post(url(name)).json()["job_id"])
    client.post(url(name, "/abort"))
    client.post(url(name))
    folder = paused._jobs[first].storage_dir
    job._forget(folder)
    run.stopped_while_waiting(paused._jobs[first])
    assert S.read(folder).attempts == {}


SECRET = "do-not-show-7731"
DAMAGE = {
    "the part": lambda m: m["study_chain"].update(design=[SECRET]),
    "the version": lambda m: m["study_chain"]["design"].update(schema_version=SECRET),
    "the attempts": lambda m: m["study_chain"]["design"].update(attempts=[SECRET]),
    "one attempt": lambda m: m["study_chain"]["design"]["attempts"].update(upgrade=SECRET),
    "a status": lambda m: m["study_chain"]["design"]["attempts"]["upgrade"].update(status=[SECRET]),
    "the chain": lambda m: m.update(study_chain=SECRET),
    "the file": None,
}  # fmt: skip


def _damage(folder, what):
    path = folder / "metadata.json"
    if DAMAGE[what] is None:
        path.write_text('{"' + SECRET)
        return
    meta = json.loads(path.read_text())
    DAMAGE[what](meta)
    path.write_text(json.dumps(meta))


@pytest.mark.parametrize("what", DAMAGE)
def test_a_damaged_design_part_is_refused_at_the_start_and_told(
    client, api_project, paused, project_storage_dir, what
):
    name = api_project("id-damaged")
    folder = project_storage_dir(name)
    S.mark_attempt(folder, "upgrade", "failed", reason="old")
    _damage(folder, what)
    before = (folder / "metadata.json").read_bytes()
    r = client.post(url(name))
    assert refusal(r) == (422, run.REFUSED)
    assert r.json()["detail"]["message"] == job.DAMAGED
    assert paused.list_jobs() == []
    r = client.get(url(name))
    assert r.status_code == 200
    assert (r.json()["state"], r.json()["reason"]) == (run.FAILED, job.DAMAGED)
    assert SECRET not in r.text
    assert refusal(client.post(url(name, "/abort"))) == (409, run.NOT_RUNNING)
    assert (folder / "metadata.json").read_bytes() == before


@pytest.mark.parametrize("what", DAMAGE)
def test_a_waiting_run_is_stopped_although_the_part_was_damaged_since(
    client, api_project, paused, project_storage_dir, what
):
    name = api_project("id-damaged-wait")
    folder = project_storage_dir(name)
    S.mark_attempt(folder, "upgrade", "failed", reason="old")
    at = client.post(url(name)).json()["job_id"]
    _damage(folder, what)
    assert client.get(url(name)).json()["state"] == run.QUEUED
    r = client.post(url(name, "/abort"))
    assert r.status_code == 200, r.text
    assert ended(at)["status"] == "aborted"


DAMAGED_FILES = [
    ("network.nc", SECRET, run.NETWORK_DAMAGED),
    ("network.nc", "", run.NETWORK_DAMAGED),
    ("solver_config.json", "{" + SECRET, run.SETTINGS_DAMAGED),
    ("solver_config.json", f'["{SECRET}"]', run.SETTINGS_DAMAGED),
    ("solver_config.json", "[]", run.SETTINGS_DAMAGED),
]


@pytest.mark.parametrize(("file", "text", "says"), DAMAGED_FILES)
def test_a_damaged_project_file_is_refused_by_name(
    client, api_project, paused, project_storage_dir, caplog, file, text, says
):
    name = api_project("id-file")
    (project_storage_dir(name) / file).write_text(text)
    r = client.post(url(name))
    assert refusal(r) == (422, run.REFUSED), r.text
    assert r.json()["detail"]["message"] == says
    assert file not in says and "start the run" in says
    assert SECRET not in r.text + caplog.text
    assert paused.list_jobs() == []


def test_a_long_start_of_one_project_does_not_hold_up_another():
    with run._starting("one"):
        assert run._starting("one").locked()
        assert not run._starting("other").locked()


def test_a_run_forgets_how_the_one_before_it_ended(
    client, api_project, paused, project_storage_dir
):
    name = api_project("id-old")
    for step in ("baseline", "upgrade"):
        S.mark_attempt(project_storage_dir(name), step, "failed", reason="old")
    assert client.get(url(name)).json()["ended_in"] == "upgrade"
    client.post(url(name))
    got = client.post(url(name, "/abort")).json()
    assert (got["reason"], got["ended_in"]) == (job.STOPPED, "baseline")
    assert states(got) == ["failed", "waiting", "waiting"]


def test_other_runs_of_the_project_go_on_beside_the_design(
    client, api_project, engine, registry_key_for
):
    """The owner's decision DESIGN-QUEUE-1: a lane of its own, one design at a time."""
    name, second = api_project("id-beside"), api_project("id-second")
    q = solve_queue.solve_queue
    client.post(url(name))
    assert engine.there.wait(60)
    assert client.get(url(name)).json()["started_at"]
    r = client.post(url(name))
    assert refusal(r) == (409, run.BUSY)
    other, new = q.enqueue_unique(
        name, project_key=registry_key_for(name), kind="solve"
    )
    assert new and ended(str(other.id))["status"] in ("completed", "failed")
    got = client.post(url(second)).json()
    assert got["state"] == run.QUEUED
    assert (
        q.get_job(uuid.UUID(got["job_id"]))["position"] == 2
    )  # the one that runs is 1
    assert client.get(url(name)).json()["state"] == run.RUNNING


def test_it_starts_and_stops_while_the_open_project_solves(
    client, api_project, paused, monkeypatch
):
    from routers import simulation

    name = api_project("id-solving")
    monkeypatch.setattr(simulation, "_solver_in_flight", lambda: True)
    assert client.post(url(name)).status_code == 202
    assert client.post(url(name, "/abort")).status_code == 200


def test_a_result_that_is_being_stored_is_not_stopped(
    client, api_project, engine, monkeypatch
):
    storing, go, keep = threading.Event(), threading.Event(), job._keep

    def slow(*args):
        storing.set()
        go.wait(60)
        keep(*args)

    monkeypatch.setattr(job, "_keep", slow)
    engine.go.set()
    name = api_project("id-storing")
    client.post(url(name))
    assert storing.wait(60)
    at = client.get(url(name)).json()["job_id"]
    assert refusal(client.post(url(name, "/abort"))) == (409, run.NOT_RUNNING)
    go.set()
    assert ended(at)["status"] == "completed"


def _edit_network(ctx):
    ctx.network.add("Bus", "added")
    ctx.network_revision += 1


def _edit_settings(ctx):
    ctx.solver_state["solver_config"].target_lole_h = 2.0


@pytest.mark.parametrize("edit", [_edit_network, _edit_settings])
def test_a_project_with_unsaved_changes_is_refused(
    client, api_project, paused, registry_key_for, edit
):
    from services.pypsa_service import PyPSAService

    name = api_project("id-unsaved")
    edit(PyPSAService.get_context(registry_key_for(name)))
    assert refusal(client.post(url(name))) == (409, run.UNSAVED)
    assert paused.list_jobs() == []


def test_a_change_in_flight_is_refused_as_busy(
    client, api_project, paused, monkeypatch
):
    from services.study_chain import feedback_run

    name = api_project("id-flight")
    probe = study_chain.NetworkProbe(None, study_chain.BUSY)
    monkeypatch.setattr(feedback_run, "_probe", lambda *_: probe)
    assert refusal(client.post(url(name))) == (409, run.BUSY)


@pytest.mark.parametrize("why", [C.LIFETIME_COST, "no critical load", "no engine"])
def test_what_cannot_be_designed_is_refused_before_anything_is_queued(
    client, api_project, paused, registry_key_for, monkeypatch, why
):
    from services.pypsa_service import PyPSAService

    name = api_project("id-goal")
    if why == "no engine":
        monkeypatch.setattr(run, "ENGINE", None)
    else:
        critical = {"index": "lole", "subject": C.CRITICAL_LOAD, "limit": 1.0}
        goal = {"minimise": why} if why == C.LIFETIME_COST else {"targets": [critical]}
        key = registry_key_for(name)
        config = PyPSAService.get_context(key).solver_state["solver_config"]
        config.design_goal = goal
        client.post(f"/api/projects/{name}", params={"force": True})
    r = client.post(url(name))
    assert refusal(r) == (422, run.REFUSED), r.text
    said = {C.LIFETIME_COST: "lowest upfront cost", "no engine": "This version"}
    assert said.get(why, "this site has no critical load") in r.text
    assert paused.list_jobs() == []


@pytest.mark.parametrize("tail", ["", "/abort"])
def test_who_does_not_hold_the_edit_lock_changes_nothing(
    client, api_project, paused, same_org_other_user, tail
):
    name = api_project("id-lock")
    if tail:
        assert client.post(url(name)).status_code == 202
    assert client.post(f"/api/projects/{name}/lock").status_code == 200
    r = same_org_other_user.post(url(name, tail))
    assert _is_lock_refusal(r), r.text
    assert [j["status"] for j in paused.list_jobs()] == ["queued"] * bool(tail)


def test_it_is_not_run_again_from_the_queue(client, api_project, paused):
    name = api_project("id-again")
    at = client.post(url(name)).json()["job_id"]
    client.post(url(name, "/abort"))
    r = client.post(f"/api/simulation/queue/{at}/requeue")
    assert refusal(r) == (409, "requeue_not_supported")
    assert "integrated design" in r.json()["detail"]["message"]


def test_a_run_changes_only_the_metadata_and_leaves_the_open_project_alone(
    client, api_project, engine, registry_key_for, project_storage_dir
):
    from services.pypsa_service import PyPSAService

    name = api_project("id-alone")
    ctx, folder = (
        PyPSAService.get_context(registry_key_for(name)),
        project_storage_dir(name),
    )
    network, revision, before = ctx.network, ctx.network_revision, _disk(folder)
    engine.go.set()
    client.post(url(name))
    while at := client.get(url(name)).json()["job_id"]:
        ended(at)
    assert (ctx.network, ctx.network_revision) == (network, revision)
    assert {path for path, _ in {*_disk(folder)} ^ {*before}} == {"metadata.json"}


# ── who may do what ──────────────────────────────────────────────────────────


def test_a_viewer_sees_the_run_and_neither_starts_nor_stops_it(world, as_user, paused):
    name = world["project"]
    viewer, editor = as_user(world["viewer"]), as_user(world["editor"])
    for tail in ("", "/abort"):
        assert refusal(viewer.post(url(name, tail))) == (403, gate.KIND)
    assert paused.list_jobs() == []
    assert editor.post(url(name)).status_code == 202
    got = viewer.get(url(name)).json()
    assert got["state"] == run.QUEUED
    assert refusal(viewer.post(url(name, "/abort"))) == (403, gate.KIND)
    assert editor.post(url(name, "/abort")).status_code == 200


def test_everyone_else_gets_the_plain_404(world, as_user, other_org_client, paused):
    member = as_user(gate._member(world["session_local"], gate._org_of(world)))
    for who in (member, other_org_client):
        for ask, tail in ((who.get, ""), (who.post, ""), (who.post, "/abort")):
            real, fake = (ask(url(x, tail)) for x in (world["project"], uuid.uuid4()))
            assert (real.status_code, real.json()) == (fake.status_code, fake.json())
            assert real.status_code == 404
    assert paused.list_jobs() == []


def test_who_lost_the_right_to_change_the_project_stores_no_result(
    world, as_user, engine
):
    name, editor = world["project"], as_user(world["editor"])
    editor.post(url(name))
    assert engine.there.wait(60)
    at = editor.get(url(name)).json()["job_id"]
    gate._set_role(world["session_local"], name, world["editor"], "viewer")
    engine.go.set()
    assert ended(at)["error"] == job.NO_WRITE
    got = editor.get(url(name)).json()
    assert (got["state"], got["reason"]) == (run.FAILED, job.NO_WRITE)
    assert editor.get(url(name)[:-4]).json()["answer"] is None


def test_who_loses_the_right_while_the_run_waits_sees_why(world, as_user, paused):
    name, editor = world["project"], as_user(world["editor"])
    at = editor.post(url(name)).json()["job_id"]
    gate._set_role(world["session_local"], name, world["editor"], "viewer")
    paused.resume()
    assert ended(at)["error"] == job.NO_WRITE
    got = editor.get(url(name)).json()
    assert (got["state"], got["reason"]) == (run.FAILED, job.NO_WRITE)


# ── how a run can end ────────────────────────────────────────────────────────


def test_an_internal_error_is_told_in_fixed_words(
    client, api_project, engine, monkeypatch
):
    def broken(*_):
        raise ValueError("/secret/path")

    monkeypatch.setattr(run, "ENGINE", broken)
    name = api_project("id-broken")
    client.post(url(name))
    for found in solve_queue.solve_queue.list_jobs():
        assert ended(found["id"])["error"] == job.CRASHED
    r = client.get(url(name))
    assert r.json()["reason"] == job.CRASHED and "secret" not in r.text


def test_a_run_cut_off_by_a_restart_is_told_and_then_settled(
    client, api_project, engine, project_storage_dir
):
    from services import solve_job_store

    name = api_project("id-cut")
    folder = project_storage_dir(name)
    client.post(url(name))
    assert engine.there.wait(60)
    left = {s: "running" for s in ("baseline", "upgrade")}

    def attempts():
        return {s: a["status"] for s, a in S.read(folder).attempts.items()}

    assert attempts() == left
    q, before = solve_queue.solve_queue, _disk(folder)
    running = dict(q._jobs), list(q._order)
    q._jobs.clear(), q._order.clear()
    try:
        got = client.get(url(name)).json()
        assert (got["state"], got["reason"]) == (run.FAILED, job.CUT_OFF)
        # The read writes nothing, so many of them at once are cheap.
        assert attempts() == left and _disk(folder) == before
        solve_job_store.reconcile_on_boot()
        assert attempts() == dict.fromkeys(left, "failed")
        assert client.get(url(name)).json()["reason"] == job.CUT_OFF
    finally:
        q._jobs.update(running[0]), q._order.extend(running[1])


def test_a_new_run_shows_nothing_of_the_one_before_it_or_of_another_project(
    client, api_project, engine
):
    other, name = api_project("id-other"), api_project("id-next")
    client.post(url(name))
    assert engine.there.wait(60)
    at = client.get(url(name)).json()["job_id"]
    client.post(url(name, "/abort"))
    ended(at)
    solve_queue.solve_queue.pause()
    try:
        got = client.post(url(name)).json()
        assert (got["state"], got["reason"], got["sets"]) == (run.QUEUED, None, None)
        assert states(got) == ["waiting"] * 3
        assert client.get(url(other)).json()["state"] == run.IDLE
    finally:
        solve_queue.solve_queue.reset_for_tests()
        solve_queue.solve_queue.resume()


@pytest.mark.parametrize(
    "reason",
    ["half \ud800", "a long note " * 2_000, "a long note " * 300_000],
    ids=["half", "long", "several MB"],
)
def test_a_note_that_no_answer_can_carry_is_shown_cleaned_and_a_new_run_can_start(
    client, api_project, project_storage_dir, engine, reason
):
    name = api_project("id-note")
    folder = project_storage_dir(name)
    S.mark_attempt(folder, "upgrade", "failed", reason="old")
    path = folder / "metadata.json"
    meta = json.loads(path.read_text())
    meta["study_chain"]["design"]["attempts"]["upgrade"]["reason"] = reason
    path.write_text(json.dumps(meta))
    got = client.get(url(name))
    assert got.status_code == 200, got.text
    said = got.json()["reason"]
    assert got.json()["state"] == run.FAILED and len(said) <= job.MOST_REASON
    assert said == job.NO_REASON if "half" in reason else said.startswith("a long note")
    engine.go.set()
    r = client.post(url(name))
    assert r.status_code == 202, r.text
    if at := r.json()["job_id"]:
        ended(at)
    assert client.get(url(name)).json()["state"] == run.IDLE
