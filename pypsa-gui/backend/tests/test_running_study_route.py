"""
template-e2e 59 item 3: `GET /results/running_study` and the study abort table.

A project switch or delete during a study used to auto-stop only the Guided
(Energy Hub) study: the frontend's abort keyed on the PyPSA lock, which no
study holds, and on the EH record. The frontend now asks this route which
studies run on the ACTIVE project, aborts each through the path the shared
table gives its key, and waits until none runs.

Pinned here:

* the table (`study_abort_table`) is exhaustive over STUDY_KEYS, its labels are
  STUDY_LABELS, every abort path is a real POST route, and the JSON fixture the
  frontend suite reads is the table, byte for byte (GK B T1);
* the route lists EVERY live study, not just the first: report generation is
  outside the study mesh and runs beside another study (T2);
* `aborting` is the live record's `stop_event.is_set()`; a record with no
  stop_event, or one that cannot be read, reads not running and never 500s;
  another project's study is never reported (T5);
* the investment-case sensitivities, the one job of that family outside
  STUDY_KEYS, run on a saved copy and never read the active project, so a
  switch cannot strand them (T3).
"""

from __future__ import annotations

import json
import re
import threading
import time
from contextlib import contextmanager

import pytest

from services.project_context import STUDY_KEYS, STUDY_LABELS
from tests.test_packaging_requirements import BACKEND

URL = "/api/results/running_study"
FIXTURE = BACKEND.parent / "frontend/src/test/fixtures/studyAbortTable.generated.json"
IDLE = {
    "study": None,
    "label": None,
    "aborting": False,
    "kind": None,
    "study_id": None,
    "running": [],
}


@contextmanager
def _live(state: dict, key: str, *, stop_event="new", **extra):
    """Park a REAL live daemon thread under ``state[key]`` (every guard reads
    ``thread.is_alive()``, so a status string alone would prove nothing)."""
    release = threading.Event()
    t = threading.Thread(target=release.wait, daemon=True, name=f"fake-{key}")
    t.start()
    rec = {
        "status": "running",
        "error": None,
        "started_at": time.time(),
        "thread": t,
        **extra,
    }
    if stop_event == "new":
        rec["stop_event"] = threading.Event()
    elif stop_event is not None:
        rec["stop_event"] = stop_event
    state[key] = rec
    try:
        yield rec
    finally:
        release.set()
        t.join(timeout=5)
        state.pop(key, None)


def _idle(body: dict) -> dict:
    """The body without `project`, which every answer carries."""
    return {k: v for k, v in body.items() if k != "project"}


def _get(client) -> dict:
    r = client.get(URL)
    assert r.status_code == 200, r.text
    return r.json()


# ── the route ─────────────────────────────────────────────────────────────


def test_idle_project_reports_no_study(client, install_network):
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    assert _idle(_get(client)) == IDLE


@pytest.mark.parametrize("key", STUDY_KEYS)
def test_each_running_key_is_reported_with_its_label(
    client, install_network, session_state, key
):
    """Parametrized over STUDY_KEYS itself: a study added later is covered."""
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    extra = {"kind": "run", "study_id": "s-1"} if key == "decision_study" else {}
    with _live(session_state(client), key, **extra):
        body = _get(client)
    assert body["study"] == key
    assert body["label"] == STUDY_LABELS[key]
    assert body["aborting"] is False
    assert [r["study"] for r in body["running"]] == [key]
    if key == "decision_study":
        assert (body["kind"], body["study_id"]) == ("run", "s-1")
    else:
        assert (body["kind"], body["study_id"]) == (None, None)


def test_aborting_reads_true_after_the_abort_route(
    client, install_network, session_state
):
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    with _live(session_state(client), "margin_loop"):
        assert _get(client)["aborting"] is False
        r = client.post("/api/results/margin_loop/abort")
        assert r.status_code == 200, r.text
        body = _get(client)
    # Still running (the worker has not reached its next check), now aborting.
    assert body["study"] == "margin_loop"
    assert body["aborting"] is True


def test_every_live_study_is_listed_not_only_the_first(
    client, install_network, session_state
):
    """★ T2. Report generation is outside the study mesh (`report_job.start`
    checks only its own slot), so it runs beside a margin loop. The route
    lists both, so the frontend can stop both before a delete."""
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    st = session_state(client)
    with _live(st, "margin_loop"), _live(st, "report_job"):
        body = _get(client)
    assert [r["study"] for r in body["running"]] == ["margin_loop", "report_job"]
    assert body["study"] == "margin_loop"


def test_a_record_with_no_stop_event_reads_not_running(
    client, install_network, session_state
):
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    with _live(session_state(client), "frontier", stop_event=None):
        assert _idle(_get(client)) == IDLE


def test_a_finished_record_that_keeps_its_stop_event_is_not_listed(
    client, install_network, session_state
):
    # Mutant review (T8): a done study's record keeps its stop_event, and
    # must never read as running (nor be "stopped" again by a switch).
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    state = session_state(client)
    done = threading.Thread(target=lambda: None, daemon=True)
    done.start()
    done.join(timeout=5)
    state["margin_loop"] = {
        "status": "done",
        "thread": done,
        "stop_event": threading.Event(),
        "error": None,
    }
    try:
        assert _idle(_get(client)) == IDLE
    finally:
        state.pop("margin_loop", None)


class _Unreadable(dict):
    def get(self, *a, **kw):
        raise RuntimeError("torn record")


class _BadEvent:
    def is_set(self):
        raise RuntimeError("no")


def test_an_unreadable_record_reads_not_running_never_a_500(
    client, install_network, session_state
):
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    st = session_state(client)
    st["mc"] = _Unreadable(status="running")
    try:
        with _live(st, "front", stop_event=_BadEvent()):
            assert _idle(_get(client)) == IDLE
    finally:
        st.pop("mc", None)


def test_another_projects_study_is_never_reported():
    """★ T5. A study runs in project A; the active project switches to B
    while it runs. The route answers for B only, and for A again on return."""
    import pypsa

    from routers.results import get_running_study
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService

    a = ProjectContext(
        network=pypsa.Network(), loaded_project="A", project_uuid="uuid-a"
    )
    b = ProjectContext(
        network=pypsa.Network(), loaded_project="B", project_uuid="uuid-b"
    )
    PyPSAService.activate_context(a)
    with _live(a.solver_state, "coupling_loop"):
        assert get_running_study()["study"] == "coupling_loop"
        PyPSAService.activate_context(b)
        body = get_running_study()
        assert _idle(body) == IDLE
        assert body["project"] == {"id": "uuid-b", "name": "B"}
        PyPSAService.activate_context(a)
        body = get_running_study()
        assert body["study"] == "coupling_loop"
        assert body["project"] == {"id": "uuid-a", "name": "A"}


def test_the_project_is_the_backends_active_one(
    client, install_network, session_ctx, _auth_db, seeded_identity
):
    """The frontend fills `{name}` in an abort path from `project`, not from
    its own store, so a tab out of step with the backend aborts the project
    the study actually runs on."""
    from tests.conftest import open_as_project
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    ctx = session_ctx(client)
    project_id = "55555555-5555-4555-8555-555555555555"
    ctx.loaded_project, ctx.project_uuid = "Backend", project_id
    open_as_project(ctx, _auth_db[1], seeded_identity)
    with _live(ctx.solver_state, "report_job"):
        body = _get(client)
    assert body["study"] == "report_job"
    assert body["project"] == {"id": project_id, "name": "Backend"}


def test_an_unbound_project_reports_null_ids(client, install_network, session_ctx):
    from tests.test_adequacy_study_swap_guard import _network

    install_network(_network())
    ctx = session_ctx(client)
    ctx.loaded_project, ctx.project_uuid = None, None
    assert _get(client)["project"] == {"id": None, "name": None}


# ── the abort table (T1) ──────────────────────────────────────────────────


def test_the_abort_table_is_exhaustive_over_study_keys():
    """★ A STUDY_KEYS entry added with no abort path fails here."""
    from services.project_context import STUDY_ABORT_PATHS, study_abort_table

    assert set(STUDY_ABORT_PATHS) == set(STUDY_KEYS)
    rows = study_abort_table()["studies"]
    assert [r["key"] for r in rows] == list(STUDY_KEYS)
    assert {r["key"]: r["label"] for r in rows} == STUDY_LABELS


def test_the_decision_study_kinds_are_exhaustive():
    from services.project_context import DECISION_STUDY_ABORT_PATHS
    from services.study import (
        supply_architecture_runner,
        system_type_map_runner,
        tornado_runner,
    )

    assert set(DECISION_STUDY_ABORT_PATHS) == {
        "run",
        tornado_runner.KIND,
        supply_architecture_runner.KIND,
        system_type_map_runner.KIND,
    }
    from services.project_context import STUDY_ABORT_PATHS

    assert STUDY_ABORT_PATHS["decision_study"] == DECISION_STUDY_ABORT_PATHS["run"]


def test_every_abort_path_is_a_real_post_route():
    import main
    from services.project_context import study_abort_table
    from tests.test_write_surface_lock_policy import _walk_routes

    table = study_abort_table()
    prefix = table["api_prefix"]
    # `_walk_routes` reaches the lazily-included routers `app.routes` hides.
    posts = {
        path
        for path, methods, _ in _walk_routes(main.app.routes)
        if "POST" in (methods or ())
    }
    paths = [r["abort_path"] for r in table["studies"]]
    paths += list(table["decision_study_kinds"].values())
    for p in paths:
        assert prefix + p in posts, f"{p} is not a mounted POST route"
        # Only the placeholders the frontend fills in.
        assert set(re.findall(r"\{(\w+)\}", p)) <= {"name", "study_id"}


def test_the_frontend_fixture_is_the_table():
    """The frontend map is checked against this file by its own suite."""
    from services.project_context import study_abort_table

    want = json.dumps(study_abort_table(), indent=2) + "\n"
    assert FIXTURE.read_text("utf-8") == want, (
        'regenerate: cd pypsa-gui/backend && python3 -c "import json;'
        "from services.project_context import study_abort_table as t;"
        f"open('{FIXTURE}','w').write(json.dumps(t(), indent=2)+'\\n')\""
    )


# ── T3: the investment-case sensitivities survive a switch ────────────────


def test_ic_sensitivities_never_read_the_active_project(monkeypatch, tmp_path):
    """★ T3. The one investment/business-case job outside STUDY_KEYS. A step
    runs from the solve queue on its job's storage_dir (a saved copy loaded
    off to the side), so switching the active project cannot detach it.
    Bite: make `run_queued` read `PyPSAService.get_active_context()`."""
    from types import SimpleNamespace

    from services import ic_sensitivity as ics
    from services.pypsa_service import PyPSAService

    def _boom(*a, **kw):
        raise AssertionError("an IC sensitivity step read the active project")

    monkeypatch.setattr(PyPSAService, "get_active_context", classmethod(_boom))
    monkeypatch.setattr(PyPSAService, "get_solver_state", classmethod(_boom))
    monkeypatch.setattr(PyPSAService, "get_network", classmethod(_boom))
    seen = {}
    monkeypatch.setattr(
        ics.S,
        "read_record",
        lambda sd: {"run_id": "r", "status": "running", "base": {}},
    )
    monkeypatch.setattr(ics.S, "set_step", lambda *a, **kw: True)

    def _evaluate(sd, project_id, base, key, stop_event, solve=None):
        seen["sd"] = sd
        return {}

    monkeypatch.setattr(ics, "evaluate", _evaluate)
    job = SimpleNamespace(
        id=1,
        project_id="p",
        storage_dir=str(tmp_path),
        solver_config_json=json.dumps({"run_id": "r", "step": "capex"}),
    )
    assert ics.run_queued(job, threading.Event()) == "completed"
    assert seen["sd"] == str(tmp_path)
