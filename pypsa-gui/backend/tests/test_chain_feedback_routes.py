# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 32 PR2: the chain feedback routes (GK B (110) F7, GK B (112) K3, K8). The queue is paused, so a started run
stays queued and no LP runs; the inputs resolver is replaced where a test is not about it."""

# ruff: noqa: F811 -- imported shared fixtures.
from __future__ import annotations

import pytest

from services import ic_sensitivity, solve_queue, study_chain
from services.study_chain import feedback_run as FR
from services.study_chain import feedback_store as S
from tests.test_asset_health_foreign_lock import (  # noqa: F401
    _is_lock_refusal,
    same_org_other_user,
)
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: F401

BODY = {"inputs": {}, "max_rounds": 3}


def _url(name, tail=""):
    return f"/api/projects/{name}/chain-feedback{tail}"


@pytest.fixture
def paused(monkeypatch):
    q = solve_queue.solve_queue
    q.reset_for_tests()
    q.pause()
    monkeypatch.setattr(
        FR,
        "resolve_inputs",
        lambda row, sd, n, req, gc: ({}, {"availability_target": 0.999}),
    )
    yield q
    q.reset_for_tests()
    q.resume()


def _kind(r):
    detail = r.json().get("detail")
    return detail.get("error_kind") if isinstance(detail, dict) else None


def _jobs(q, kind=None):
    return [j for j in q.list_jobs() if kind is None or j["kind"] == kind]


def test_a_start_queues_one_chain_feedback_job_and_the_get_shows_it(
    client, api_project, paused
):
    name = api_project("cf-start")
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 202, r.text
    assert (
        r.json()["job"]["kind"] == "chain_feedback"
        and r.json()["job"]["status"] == "queued"
    )
    got = client.get(_url(name)).json()
    assert (
        got["job"]["id"] == r.json()["job"]["id"]
        and got["run"] is None
        and got["checked"] is True
    )


def test_a_second_start_is_refused_by_the_queue_not_only_by_the_lock(
    client, api_project, paused, project_row
):
    """K3: the first run is queued, its log not written yet, so only `enqueue_unique` can refuse the second."""
    from services import project_registry

    name = api_project("cf-twice")
    assert client.post(_url(name), json=BODY).status_code == 202
    assert (
        S.read(project_registry.project_dir(project_row(name))) is None
    )  # no log: nothing but the queue refuses
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_project_busy"
    assert "chain_feedback job queued" in r.json()["detail"]["message"]
    assert len(_jobs(paused, "chain_feedback")) == 1


def test_another_job_on_the_project_refuses_the_start(
    client, api_project, paused, project_row
):
    from services import project_registry

    name = api_project("cf-busy")
    row = project_row(name)
    paused.enqueue_unique(
        name, project_key=project_registry.registry_key(row), kind="solve"
    )
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_project_busy"
    assert "solve job queued" in r.json()["detail"]["message"]
    assert _jobs(paused, "chain_feedback") == []


def test_a_run_another_process_still_leases_refuses_the_start(
    client, api_project, paused, project_row
):
    """K2: no job of it is in this queue, so the log itself refuses the start, and it is left as it is."""
    import time

    from services import project_registry

    name = api_project("cf-leased")
    sd = project_registry.project_dir(project_row(name))
    S.start(
        sd,
        "run-far",
        settings={
            "owner_replica_id": "another-process",
            "job_id": "job-far",
            "lease_until": time.time() + 60,
        },
    )
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_running"
    assert _jobs(paused) == []
    assert "try again in a few minutes" in r.json()["detail"]["message"]
    assert S.read(sd)["run_id"] == "run-far" and S.read(sd)["status"] == "running"


def test_a_save_whose_inputs_cannot_be_read_is_refused(
    client, api_project, paused, monkeypatch
):
    name = api_project("cf-unreadable")
    monkeypatch.setattr(FR, "_fingerprint", lambda ctx: (None, frozenset()))
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_unsaved"
    assert "cannot be read" in r.json()["detail"]["message"]
    assert _jobs(paused) == []


def test_the_jobs_project_row_is_usable_on_its_own_or_none(
    client, api_project, project_row
):
    import uuid

    row = project_row(api_project("cf-row"))
    assert FR._row(str(row.id)).name == "cf-row"
    assert FR._row(str(uuid.uuid4())) is None


def test_a_running_sensitivity_chain_refuses_the_start(
    client, api_project, paused, monkeypatch
):
    """F7: the #3008 chain between its steps holds no job; its record is read."""
    name = api_project("cf-sens")
    monkeypatch.setattr(ic_sensitivity, "settle", lambda sd: {"status": "running"})
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_project_busy"
    assert _jobs(paused, "chain_feedback") == []


def test_a_queued_run_refuses_a_sensitivity_job_on_the_project(
    client, api_project, paused, project_row
):
    """F7, the other order: the run's job holds the project's one queue slot."""
    from services import project_registry

    name = api_project("cf-order")
    assert client.post(_url(name), json=BODY).status_code == 202
    key = project_registry.registry_key(project_row(name))
    job, created = paused.enqueue_unique(name, project_key=key, kind="ic_sensitivity")
    assert not created and job.kind == "chain_feedback"


def test_an_open_project_that_differs_from_its_save_is_refused(
    client, api_project, paused, monkeypatch
):
    name = api_project("cf-unsaved")
    monkeypatch.setattr(
        FR,
        "_probe",
        lambda n, k: study_chain.NetworkProbe(
            "fp-edited", None, frozenset({"fp-edited"})
        ),
    )
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_unsaved"
    assert _jobs(paused, "chain_feedback") == []


def test_an_edit_in_flight_is_refused_as_busy(client, api_project, paused, monkeypatch):
    name = api_project("cf-inflight")
    monkeypatch.setattr(
        FR,
        "_probe",
        lambda n, k: study_chain.NetworkProbe(None, study_chain.BUSY),
    )
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_project_busy"


@pytest.mark.parametrize(
    "body",
    [
        {"inputs": {}, "max_rounds": 9},
        {"inputs": {}, "max_rounds": 0},
        {"inputs": {}, "budget_s": -1},
        {"inputs": {"ram_rows": []}},
    ],
)
def test_refused_settings_are_422_and_queue_nothing(client, api_project, paused, body):
    name = api_project("cf-bad")
    r = client.post(_url(name), json=body)
    assert r.status_code == 422 and _kind(r) == "chain_feedback_refused"
    assert _jobs(paused) == []


def test_no_availability_target_is_refused(client, api_project, paused, monkeypatch):
    name = api_project("cf-target")
    monkeypatch.setattr(
        FR, "resolve_inputs", lambda *a: ({}, {"availability_target": None})
    )
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 422 and _kind(r) == "chain_feedback_refused"


def test_abort_stops_a_queued_run_and_then_has_nothing_to_stop(
    client, api_project, paused
):
    name = api_project("cf-abort")
    job = client.post(_url(name), json=BODY).json()["job"]
    r = client.post(_url(name, "/abort"))
    assert r.status_code == 200
    assert paused.get_job(__import__("uuid").UUID(job["id"]))["status"] == "aborted"
    r = client.post(_url(name, "/abort"))
    assert r.status_code == 409 and _kind(r) == "chain_feedback_not_running"


def test_a_finished_run_is_not_run_again_from_the_queue(client, api_project, paused):
    """A copy of the job would be a plain solve with the loop's request as its settings, saved over the project."""
    name = api_project("cf-again")
    job = client.post(_url(name), json=BODY).json()["job"]
    assert client.post(_url(name, "/abort")).status_code == 200
    r = client.post(f"/api/simulation/queue/{job['id']}/requeue")
    assert r.status_code == 409 and _kind(r) == "chain_feedback_requeue"
    assert [j["id"] for j in _jobs(paused)] == [job["id"]]


def test_a_finished_run_is_not_run_again_after_a_restart(client, api_project, paused):
    """The job is only in the database then, and its row says its kind."""
    name = api_project("cf-restart")
    job = client.post(_url(name), json=BODY).json()["job"]
    assert client.post(_url(name, "/abort")).status_code == 200
    paused.reset_for_tests()
    paused.pause()
    assert _jobs(paused) == []
    r = client.post(f"/api/simulation/queue/{job['id']}/requeue")
    assert r.status_code == 409 and _kind(r) == "chain_feedback_requeue"
    assert _jobs(paused) == []


def test_an_imported_log_with_a_far_off_lease_does_not_block_a_start(
    client, api_project, paused, project_row
):
    from services import project_registry

    name = api_project("cf-imported")
    sd = project_registry.project_dir(project_row(name))
    S.start(
        sd,
        "run-far",
        settings={"owner_replica_id": "another-process", "lease_until": 1e18},
    )
    assert client.post(_url(name), json=BODY).status_code == 202
    assert S.read(sd)["status"] == "interrupted"


def test_a_value_too_large_to_use_is_refused_and_not_echoed_whole(
    client, api_project, paused
):
    name = api_project("cf-huge")
    for body in ({"budget_s": 10**400}, {"max_rounds": "9" * 100_000}):
        r = client.post(_url(name), json={"inputs": {}, **body})
        assert r.status_code == 422 and _kind(r) == "chain_feedback_refused"
        assert len(r.text) < 1000
    assert _jobs(paused) == []


@pytest.mark.parametrize("tail", ["", "/abort"])
def test_each_write_is_refused_under_a_foreign_lock(
    client, api_project, paused, same_org_other_user, tail
):  # noqa: F811
    """K8 (#2679): the edit lock, per write route; nothing is queued or stopped."""
    name = api_project(f"cf-lock{tail.replace('/', '-')}")
    if tail:
        assert client.post(_url(name), json=BODY).status_code == 202
    assert client.post(f"/api/projects/{name}/lock").status_code == 200
    r = same_org_other_user.post(_url(name, tail), json=BODY)
    assert _is_lock_refusal(r), r.text
    assert len(_jobs(paused, "chain_feedback")) == (1 if tail else 0)
    assert all(j["status"] == "queued" for j in _jobs(paused, "chain_feedback"))


def test_a_whole_run_leaves_the_open_project_and_its_saved_files_alone(
    client, api_project, project_row, monkeypatch
):
    """F5, K7: the real load, snapshot, private solving context and template, with the sizing loop faked. The
    resident project's network, revision and solver state are unchanged, and of the saved files only the
    metadata (the study chain's entry) changes."""
    import dataclasses
    import json
    import os
    import threading
    import uuid
    from types import SimpleNamespace

    from services import project_registry
    from services.pypsa_service import PyPSAService
    from services.study_chain import feedback_template as FT
    from tests import test_sizing_loop_commercial as M
    from tests.test_chain_feedback_template_wiring import Sizing

    name = api_project("cf-iso")
    row = project_row(name)
    key, sd = project_registry.registry_key(row), str(project_registry.project_dir(row))
    resident = PyPSAService.get_context(key)
    assert (
        resident is not None and resident.loaded_project == name
    )  # the run is checked against an open project
    before = {
        "network": id(resident.network),
        "revision": getattr(resident, "network_revision", None),
        "state": repr(sorted((resident.solver_state or {}).items())),
        "fp": study_chain.network_probe(name, key).fingerprint,
    }
    files = {
        f: open(os.path.join(sd, f), "rb").read()
        for f in os.listdir(sd)
        if os.path.isfile(os.path.join(sd, f))
    }
    fp, _ = FR._fingerprint(FR._load(sd, name))
    inputs = {**dataclasses.asdict(M._inputs()), "availability_target": 0.99}
    job = SimpleNamespace(
        id=uuid.uuid4(),
        storage_dir=sd,
        project_id=name,
        project_key=key,
        solver_config_json=json.dumps(
            {
                "run_id": "iso",
                "project_uuid": str(row.id),
                "request": {},
                "grid_code": None,
                "max_rounds": 2,
                "budget_s": None,
                "fingerprint": fp,
            }
        ),
    )
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    seen = {}
    real_template = FT.Template

    def template(*a, **kw):
        t = real_template(*a, **kw)
        seen["snap"] = kw["storage_dir"]
        seen["network"] = a[0]
        return t

    monkeypatch.setattr(FT, "Template", template)
    status, _error = FR.run_queued(
        job,
        threading.Event(),
        resolve=lambda *a: (M.SolverConfig(), inputs),
        sizing=Sizing(),
    )
    assert status in ("completed", "failed")
    log = S.read(sd)
    assert log["run_id"] == "iso" and log["status"] != "running"
    assert seen["snap"] and not os.path.exists(seen["snap"])
    assert seen["network"] is not resident.network
    after_resident = PyPSAService.get_context(key)
    assert id(after_resident.network) == before["network"]
    assert getattr(after_resident, "network_revision", None) == before["revision"]
    assert repr(sorted((after_resident.solver_state or {}).items())) == before["state"]
    assert study_chain.network_probe(name, key).fingerprint == before["fp"]
    now = {
        f: open(os.path.join(sd, f), "rb").read()
        for f in os.listdir(sd)
        if os.path.isfile(os.path.join(sd, f))
    }
    changed = {f for f in set(files) | set(now) if files.get(f) != now.get(f)}
    assert changed <= {"metadata.json"}, changed


def _wait_terminal(q, job_id, timeout=60):
    import time
    import uuid

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = q.get_job(uuid.UUID(job_id))
        if got and got["status"] in ("completed", "failed", "aborted", "interrupted"):
            return got
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} did not end: {got}")


@pytest.mark.parametrize(
    "body, status, error",
    [
        (lambda job, stop: FR.RunEnd("completed"), "completed", None),
        (lambda job, stop: FR.RunEnd("aborted"), "aborted", None),
        (lambda job, stop: FR.RunEnd("failed", "why"), "failed", "why"),
        (
            lambda job, stop: (_ for _ in ()).throw(RuntimeError("worker died")),
            "failed",
            "RuntimeError: worker died",
        ),
    ],
)
def test_the_queue_runs_a_chain_feedback_job_to_its_end(
    client, api_project, paused, monkeypatch, body, status, error
):
    name = api_project("cf-queue")
    job = client.post(_url(name), json=BODY).json()["job"]
    monkeypatch.setattr(FR, "run_queued", body)
    paused.resume()
    got = _wait_terminal(paused, job["id"])
    assert got["status"] == status and got["error"] == error


def test_a_run_cancelled_before_it_starts_writes_no_log(
    client, api_project, paused, project_row, monkeypatch
):
    from services import project_registry

    name = api_project("cf-cancel")
    job = client.post(_url(name), json=BODY).json()["job"]
    ran = []
    monkeypatch.setattr(
        FR, "run_queued", lambda job, stop: ran.append(job) or FR.RunEnd("completed")
    )
    assert client.post(_url(name, "/abort")).status_code == 200
    paused.resume()
    assert _wait_terminal(paused, job["id"])["status"] == "aborted"
    assert ran == [] and S.read(project_registry.project_dir(project_row(name))) is None


def test_a_viewer_is_refused_both_writes_and_may_read_the_status(
    world, as_user, paused
):  # noqa: F811
    """K8 / F7 viewer rows: start and abort are `project_view_only` and queue or stop nothing. The status read
    stays open to a viewer (VIEWER-ROLE-1: a viewer reads everything in the project); it settles only a run whose
    worker is gone, as the scenario bundle's GET does."""
    from services.project_write_gate import KIND

    viewer = as_user(world["viewer"])
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    for tail in ("", "/abort"):
        r = viewer.post(_url(world["project"], tail), json=BODY)
        assert r.status_code == 403 and _kind(r) == KIND, (tail, r.text)
    assert _jobs(paused) == []
    got = viewer.get(_url(world["project"]))
    assert got.status_code == 200 and got.json()["run"] is None


def test_a_run_that_fails_before_its_log_says_why(
    client, api_project, paused, monkeypatch
):
    """The project row is gone when the job runs: no log is written, so the job and the GET name the reason."""
    name = api_project("cf-gone")
    job = client.post(_url(name), json=BODY).json()["job"]
    monkeypatch.setattr(FR, "_row", lambda uid: None)
    paused.resume()
    got = _wait_terminal(paused, job["id"])
    assert got["status"] == "failed" and got["error"] == "the project is gone"
    seen = client.get(_url(name)).json()
    assert seen["run"] is None and seen["job"] is None
    assert seen["failed_job"]["id"] == job["id"]
    assert seen["failed_job"]["error"] == "the project is gone"


def test_a_log_the_run_could_not_end_is_settled_after_the_job(
    client, api_project, paused, project_row, monkeypatch
):
    from services import project_registry

    name = api_project("cf-late")
    sd = project_registry.project_dir(project_row(name))
    job = client.post(_url(name), json=BODY).json()["job"]

    def body(job, stop):
        S.start(
            sd,
            "run-late",
            settings={"owner_replica_id": FR._replica(), "job_id": str(job.id)},
        )
        S.begin_attempt(sd, "run-late")
        return FR.RunEnd("failed", "metadata lock busy")

    monkeypatch.setattr(FR, "run_queued", body)
    paused.resume()
    _wait_terminal(paused, job["id"])
    import time

    end = time.monotonic() + 10
    while S.read(sd)["status"] == "running" and time.monotonic() < end:
        time.sleep(0.02)
    assert S.read(sd)["status"] == "interrupted"
    stage = next(
        x for x in study_chain.chain_state(sd)["stages"] if x["stage"] == "planning"
    )
    assert stage["attempt"]["status"] == "failed"


def test_a_failure_before_the_log_shows_beside_an_earlier_converged_run(
    client, api_project, paused, project_row, monkeypatch
):
    from services import project_registry

    name = api_project("cf-earlier")
    sd = project_registry.project_dir(project_row(name))
    row = {"round": 1, "plan": {"status": "converged", "cost_eur": 1.0}, "held": {}}
    S.start(sd, "run-old", settings={"job_id": "job-old"})
    S.save_round(sd, "run-old", row)
    S.finish(sd, "run-old", "converged", "converged", network_fingerprint="fp")
    assert client.get(_url(name)).json()["failed_job"] is None

    job = client.post(_url(name), json=BODY).json()["job"]
    monkeypatch.setattr(FR, "_row", lambda uid: None)
    paused.resume()
    _wait_terminal(paused, job["id"])
    seen = client.get(_url(name)).json()
    assert seen["run"]["run_id"] == "run-old" and seen["state"]["converged"]
    assert seen["failed_job"]["id"] == job["id"]
    assert seen["failed_job"]["error"] == "the project is gone"


def test_a_save_as_copy_of_a_running_project_can_start_its_own_run(
    client, api_project, paused, project_row, monkeypatch
):
    """The source's run goes on; the copy's log and planning attempt are not its own, so they end there."""
    import threading

    from services import project_registry

    name, copy = api_project("cf-source"), "cf-source copy"
    sd = project_registry.project_dir(project_row(name))
    began, let_go = threading.Event(), threading.Event()

    def body(job, stop):
        S.start(
            sd,
            "run-src",
            settings={
                "owner_replica_id": FR._replica(),
                "job_id": str(job.id),
                "folder": FR._folder(job.storage_dir),
            },
        )
        S.begin_attempt(sd, "run-src")
        began.set()
        let_go.wait(60)
        return FR.RunEnd("completed")

    monkeypatch.setattr(FR, "run_queued", body)
    job = client.post(_url(name), json=BODY).json()["job"]
    paused.resume()
    try:
        assert began.wait(30)
        paused.pause()  # the copy's own job then stays queued
        r = client.post(f"/api/projects/{copy}", params={"rebind": True})
        assert r.status_code == 200, r.text
        copied = project_registry.project_dir(project_row(copy))
        assert S.read(copied)["status"] == "running"  # carried as it was
        r = client.post(_url(copy), json=BODY)
        assert r.status_code == 202, r.text
        assert S.read(copied)["status"] == "interrupted"
        stage = next(
            x
            for x in study_chain.chain_state(copied)["stages"]
            if x["stage"] == "planning"
        )
        assert stage["attempt"]["status"] == "failed"
        assert client.get(_url(name)).json()["state"]["status"] == "running"
    finally:
        let_go.set()
    assert _wait_terminal(paused, job["id"])["status"] == "completed"


def test_the_status_read_never_waits_on_the_run_lock(client, api_project, paused):
    name = api_project("cf-nowait")
    with FR._LOCK:
        got = client.get(_url(name))
    assert got.status_code == 200 and got.json()["checked"] is False


def test_a_busy_metadata_lock_is_a_named_refusal(
    client, api_project, paused, monkeypatch
):
    name = api_project("cf-metabusy")

    def busy(*a, **kw):
        raise TimeoutError("metadata lock busy")

    monkeypatch.setattr(FR, "settle", busy)
    monkeypatch.setattr(FR, "_settle", busy)
    for r in (client.get(_url(name)), client.post(_url(name), json=BODY)):
        assert r.status_code == 409 and _kind(r) == "project_metadata_busy"
    assert _jobs(paused) == []


def test_an_unreadable_store_is_a_named_refusal(
    client, api_project, paused, monkeypatch
):
    name = api_project("cf-store")

    def unreadable(*a, **kw):
        raise study_chain.StudyChainStoreError("not readable")

    monkeypatch.setattr(FR, "settle", unreadable)
    monkeypatch.setattr(FR, "_settle", unreadable)
    for r in (client.get(_url(name)), client.post(_url(name), json=BODY)):
        assert r.status_code == 409 and _kind(r) == "chain_feedback_store"


@pytest.mark.parametrize("which", ["inputs", "transformer", "sizing", "value"])
def test_inputs_that_do_not_resolve_are_refused_in_their_own_words(
    client, api_project, paused, monkeypatch, which
):
    from services.adequacy.sizing_loop_runner import (
        SizingLoopRefusal,
        TransformerSizesRefusal,
    )
    from services.compare.intent_inputs import IntentInputsRefusal

    exc = {
        "inputs": IntentInputsRefusal("Grid link: none is marked"),
        "transformer": TransformerSizesRefusal("Transformer sizes: none fits the link"),
        "sizing": SizingLoopRefusal("no units"),
        "value": ValueError("bad"),
    }[which]

    def resolve(*a):
        raise exc

    name = api_project(f"cf-refuse-{which}")
    monkeypatch.setattr(FR, "resolve_inputs", resolve)
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 422 and _kind(r) == "chain_feedback_refused"
    message = r.json()["detail"]["message"]
    if which in ("inputs", "transformer"):
        assert message == str(exc)
    else:
        assert message == f"The feedback loop cannot run: {exc}"
    assert _jobs(paused) == []


# ── the queue's runner, called on its own ──────────────────────────────────


@pytest.fixture
def runner(monkeypatch):
    """`_run_chain_feedback_job` with its claim, end, body and settle recorded."""
    import uuid
    from types import SimpleNamespace

    q = solve_queue.solve_queue
    seen = SimpleNamespace(claim="claimed", ran=[], ended=[], settled=[])
    monkeypatch.setattr(q, "_claim", lambda job, stop, log: seen.claim)
    monkeypatch.setattr(
        q,
        "_finish",
        lambda job, status, error=None: seen.ended.append((status, error)),
    )
    monkeypatch.setattr(
        FR,
        "run_queued",
        lambda job, stop: seen.ran.append(job) or FR.RunEnd("completed"),
    )
    monkeypatch.setattr(FR, "settle", seen.settled.append)

    def go(storage_dir="sd"):
        q._run_chain_feedback_job(
            SimpleNamespace(id=uuid.uuid4(), project_id="p", storage_dir=storage_dir)
        )
        return seen

    return SimpleNamespace(go=go, seen=seen)


def test_a_parked_job_is_not_run_and_not_ended(runner):
    """A desktop quit drains the queue: the job stays queued for the next boot."""
    runner.seen.claim = "parked"
    seen = runner.go()
    assert seen.ran == [] and seen.ended == [] and seen.settled == []


def test_a_job_cancelled_as_it_is_claimed_ends_aborted_unrun(runner):
    runner.seen.claim = "cancelled"
    seen = runner.go()
    assert seen.ran == [] and seen.ended == [("aborted", None)]


def test_a_job_without_a_storage_directory_fails_unrun(runner):
    seen = runner.go(storage_dir=None)
    assert seen.ran == [] and seen.settled == []
    [(status, error)] = seen.ended
    assert status == "failed" and "no authorized storage directory" in error


def test_a_settle_that_raises_after_the_job_does_not_reach_the_worker(
    runner, monkeypatch
):
    def raises(sd):
        raise TimeoutError("busy")

    monkeypatch.setattr(FR, "settle", raises)
    assert runner.go().ended == [("completed", None)]


def test_a_feedback_job_records_no_run_of_its_project(
    client, api_project, paused, monkeypatch
):
    """Its solves are private copies, so it counts with the chained kinds."""
    from services import run_evidence

    recorded = []
    for f in ("start_queue_run", "publish_queue_run"):
        monkeypatch.setattr(
            run_evidence, f, lambda job, f=f, **kw: recorded.append((f, job.kind))
        )
    monkeypatch.setattr(FR, "run_queued", lambda job, stop: FR.RunEnd("completed"))
    job = client.post(_url(api_project("cf-evidence")), json=BODY).json()["job"]
    paused.resume()
    _wait_terminal(paused, job["id"])
    assert recorded == []


def test_the_job_carries_the_whole_request(
    client, api_project, paused, project_row, monkeypatch
):
    import json
    import uuid

    name = api_project("cf-spec")
    row = project_row(name)
    seen = []

    def resolve(row, sd, network, request, grid_code):
        seen.append((dict(request), grid_code))
        return {}, {"availability_target": 0.999}

    monkeypatch.setattr(FR, "resolve_inputs", resolve)
    body = {
        "inputs": {"sk_mva": 250.0},
        "max_rounds": 3,
        "budget_s": 60,
        "grid_code": "some-code",
    }
    job = client.post(_url(name), json=body).json()["job"]
    assert seen == [({"sk_mva": 250.0}, "some-code")]
    spec = json.loads(paused._jobs[uuid.UUID(job["id"])].solver_config_json)
    assert spec.pop("run_id") and spec.pop("fingerprint")
    assert spec == {
        "project_uuid": str(row.id),
        "request": {"sk_mva": 250.0},
        "grid_code": "some-code",
        "max_rounds": 3,
        "budget_s": 60.0,
    }


def test_a_project_that_is_not_open_can_start(client, api_project, paused, monkeypatch):
    name = api_project("cf-closed")
    monkeypatch.setattr(study_chain, "_resident", lambda n, k: None)
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 202, r.text


def test_a_job_gone_from_the_queue_at_once_is_still_named(
    client, api_project, paused, monkeypatch
):
    name = api_project("cf-dismissed")
    monkeypatch.setattr(paused, "get_job", lambda job_id: None)
    job = client.post(_url(name), json=BODY).json()["job"]
    assert job["id"] == _jobs(paused, "chain_feedback")[0]["id"]
    assert job["status"] == "queued"


def test_a_project_deleted_since_it_was_resolved_is_not_found():
    import uuid
    from types import SimpleNamespace

    from fastapi import HTTPException

    from routers import chain_feedback

    with pytest.raises(HTTPException) as got:
        chain_feedback._row(
            SimpleNamespace(get=lambda *a: None),
            SimpleNamespace(uuid=str(uuid.uuid4()), name="p"),
        )
    assert got.value.status_code == 404


def test_a_start_beside_this_processes_own_run_says_to_wait_or_stop_it(
    client, api_project, paused, project_row, monkeypatch
):
    from services import project_registry

    name = api_project("cf-own")
    sd = project_registry.project_dir(project_row(name))
    S.start(sd, "run-own", settings={"owner_replica_id": FR._replica(), "job_id": "j"})
    monkeypatch.setattr(FR, "_job_status", lambda job_id: "running")
    r = client.post(_url(name), json=BODY)
    assert r.status_code == 409 and _kind(r) == "chain_feedback_running"
    assert "stop it" in r.json()["detail"]["message"]


def test_reading_the_study_chain_ends_a_dead_runs_planning_attempt(
    client, api_project, project_row
):
    from services import project_registry

    name = api_project("cf-dead")
    sd = project_registry.project_dir(project_row(name))
    S.start(sd, "run-dead", settings={"owner_replica_id": "far", "lease_until": 1.0})
    S.begin_attempt(sd, "run-dead")
    got = client.get(f"/api/projects/{name}/study-chain").json()
    stage = next(x for x in got["stages"] if x["stage"] == "planning")
    assert stage["attempt"]["status"] == "failed"
    assert S.read(sd)["status"] == "interrupted"


def test_the_study_chain_is_still_read_when_its_run_cannot_be_settled(
    client, api_project, monkeypatch
):
    name = api_project("cf-unsettled")

    def unreadable(*a, **kw):
        raise study_chain.StudyChainStoreError("not readable")

    monkeypatch.setattr(FR, "settle", unreadable)
    assert client.get(f"/api/projects/{name}/study-chain").status_code == 200
