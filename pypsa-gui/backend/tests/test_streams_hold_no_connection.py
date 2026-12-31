"""
A stream or a file gives its database connection back before the client reads it.

FastAPI ends a `yield` dependency only once the answer has been sent, so a route
that keeps `db` open holds a connection for as long as the slowest client reads.
Every such route is found from the code (`stream_routes`) and opened here.
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import io
import threading
import time
import uuid
import zipfile

import anyio
import pytest

import main
from db.models import Session as SessionRow
from routers import simulation as sim
from services import gridspine_service as gs
from services.log_stream import log_events
from services.solve_queue import SolveJob, solve_queue
from services.stream_access import DRAFT
from tests import test_gridspine_router as gridspine
from tests import test_report_routes as reports
from tests import test_serve_spa as spa
from tests import test_viewer_role_gate as roles
from tests.conftest import attach_session, build_network
from tests.slow_reader import connections, read_slowly, request_app  # noqa: F401 (fixture)
from tests.stream_routes import stream_and_file_routes
from tests.test_lv11c_progress_resume import owned  # noqa: F401 (fixture)

dist = spa.dist
local_spa_client = spa.local_spa_client
study = gridspine.study


@pytest.fixture(autouse=True)
def _no_jobs_left():
    yield
    solve_queue.reset_for_tests()


# ── One opener per route: it returns what the client reads ──────────────────


def _network(path):
    def open_(get):
        network = build_network()
        first, last = network.buses.index[0], network.buses.index[-1]
        network.add("Link", "link", bus0=first, bus1=last, p_nom=1)
        get("install_network")(network, name="Streams")
        return get("client"), path

    return open_


def _project(path):
    def open_(get):
        name = get("api_project")("streams")
        return get("client"), f"/api/projects/{name}/{path}"

    return open_


def _upload(get):
    client, url = _project("uploads")(get)
    stored = client.post(
        url, files={"file": ("notes.txt", b"some notes", "text/plain")}
    )
    assert stored.status_code == 200, stored.text
    return client, f"{url}/{stored.json()['file_id']}/blob"


def _figure(get):
    client, url = _project("reports")(get)
    report = reports._seed(get("project_storage_dir")("streams"))
    return client, f"{url}/{report}/figures/fig"


def _handoff(get):
    made = get("study")
    _engine, session_local = get("_auth_db")
    with session_local() as db:
        project = db.get(gridspine.Project, uuid.UUID(made["id"]))
        target = gs.gridspine_dir(project) / "bundle_h7.zip"
    with zipfile.ZipFile(target, "w") as zf:
        zf.writestr("bundle_h7/manifest.json", "{}")

    def written(project, hour):
        return target

    get("monkeypatch").setattr(gs, "export_handoff_bundle", written)
    return get("client"), "/api/gridspine/Router Study/bundles/7"


FILES = {
    ("GET", "/api/io/export/csv"): (_network("/api/io/export/csv"), b"PK"),
    ("GET", "/api/io/export/excel"): (_network("/api/io/export/excel"), b"PK"),
    ("GET", "/api/io/export/matpower"): (
        _network("/api/io/export/matpower"),
        b"function mpc",
    ),
    ("GET", "/api/io/export/netcdf"): (_network("/api/io/export/netcdf"), b"\x89HDF"),
    ("GET", "/api/network/generators/template"): (
        _network("/api/network/generators/template"),
        b"PK",
    ),
    ("GET", "/api/network/links/template"): (
        _network("/api/network/links/template"),
        b"PK",
    ),
    ("GET", "/api/network/loads/template"): (
        _network("/api/network/loads/template"),
        b"PK",
    ),
    ("GET", "/api/network/snapshots/weightings.csv"): (
        _network("/api/network/snapshots/weightings.csv"),
        b"snapshot,",
    ),
    ("GET", "/api/projects/{name}/bundle"): (_project("bundle"), b"PK"),
    ("GET", "/api/projects/{name}/workbook"): (_project("workbook"), b"PK"),
    ("GET", "/api/projects/{name}/uploads/{file_id}/blob"): (_upload, b"some notes"),
    ("GET", "/api/projects/{name}/reports/{report_id}/figures/{figure_id}"): (
        _figure,
        reports._PNG,
    ),
    ("GET", "/api/gridspine/{name}/bundles/{hour}"): (_handoff, b"PK"),
    ("GET", "/{full_path:path}"): (
        lambda get: (get("local_spa_client"), "/brand.css"),
        b"body{}",
    ),
}
ELSEWHERE = {
    ("GET", "/api/simulation/log_stream"): "test_the_simulation_log",
    ("GET", "/api/simulation/queue/{job_id}/log_stream"): "test_a_jobs_log",
    ("GET", "/api/chat/{session_id}/progress"): "test_the_progress_stream",
    (
        "POST",
        "/api/chat/stream",
    ): "test_chat_turn_pool.test_connections_in_use_while_turns_wait",
    ("HEAD", "/{full_path:path}"): "sends no body; GET runs the same code",
}


def test_every_stream_and_file_route_is_opened_by_a_test():
    assert stream_and_file_routes(main.app) == FILES.keys() | ELSEWHERE.keys()


@pytest.mark.parametrize("route", sorted(FILES), ids=lambda r: r[1])
def test_a_file_that_is_read_slowly(route, request, connections):
    opener, starts = FILES[route]
    client, url = opener(request.getfixturevalue)
    answer = read_slowly(client, url, connections)
    assert answer.status == 200, answer.body[:300]
    assert answer.body.startswith(starts)
    assert len(answer.held) >= 2 and set(answer.held) == {0}


@pytest.mark.parametrize(
    "path",
    [
        "bundle",
        "workbook",
        f"uploads/{'0' * 32}/blob",
        f"reports/{'0' * 16}/figures/fig",
    ],
)
def test_another_orgs_file_stays_a_404(
    client, api_project, other_org_client, connections, path
):
    name = api_project("private")
    theirs = read_slowly(other_org_client, f"/api/projects/{name}/{path}", connections)
    missing = read_slowly(
        other_org_client, f"/api/projects/nowhere/{path}", connections
    )
    assert theirs.status == missing.status == 404
    assert theirs.body.replace(b"private", b"nowhere") == missing.body


def test_another_orgs_handoff_bundle_stays_a_404(study, other_org_client, connections):
    theirs = read_slowly(
        other_org_client, "/api/gridspine/Router Study/bundles/7", connections
    )
    assert theirs.status == 404


def test_the_bundle_holds_the_project(client, api_project):
    name = api_project("whole")
    got = client.get(f"/api/projects/{name}/bundle")
    with zipfile.ZipFile(io.BytesIO(got.content)) as zf:
        assert "network.nc" in zf.namelist()
    assert f"{name}.pypsaproj.zip" in got.headers["content-disposition"]


# ── Live streams ────────────────────────────────────────────────────────────


@pytest.fixture
def session_run(client, session_ctx):
    """A run in this client's session: its log queue and its state."""
    ctx = session_ctx(client)
    log = sim.BufferedLogQueue()

    def state(**kw):
        with ctx.solver_state_lock:
            ctx.solver_state.update(kw)

    state(status="running", condition=None, objective=None, log_queue=log)
    yield log, state
    state(status="idle", log_queue=None)


def test_the_simulation_log(client, session_run, connections):
    log, _state = session_run
    log.put("before")
    answer = read_slowly(
        client,
        "/api/simulation/log_stream",
        connections,
        parts=4,
        on_part=lambda n: log.put(f"live {n}"),
    )
    assert b"data: live 1\n\n" in answer.body
    assert set(answer.held) == {0}


def _later(what) -> None:
    def wait():
        time.sleep(0.2)
        what()

    threading.Thread(target=wait, daemon=True).start()


@pytest.mark.parametrize("late", ["a last line", None])
def test_what_arrives_just_after_the_status_is_still_read(client, session_run, late):
    log, state = session_run
    state(status="completed", condition="optimal")
    _later(lambda: log.put(late))
    body = client.get("/api/simulation/log_stream").text
    assert ("data: a last line\n\n" if late else "event: done") in body


def test_the_simulation_log_ends_soon_after_a_run_without_an_end_mark(
    client, session_run
):
    _log, state = session_run
    state(status="failed")
    start = time.monotonic()
    body = client.get("/api/simulation/log_stream").text
    assert body.startswith("event: done\n") and '"status": "failed"' in body
    assert 0.4 < time.monotonic() - start < 5


@pytest.fixture
def job(client, api_project, session_ctx):
    """A running job of this client's project, with a log and no solver behind it."""
    name = api_project("queued")
    ctx = session_ctx(client)
    log = sim.BufferedLogQueue()
    made = SolveJob(
        id=uuid.uuid4(),
        project_id=name,
        project_key=f"{ctx.org_id}:{ctx.project_uuid}",
        enqueued_at=0.0,
    )
    made.status = "running"
    made.log_queue = log
    with solve_queue._lock:
        solve_queue._jobs[made.id] = made
        solve_queue._order.append(made.id)
    return made


def test_a_jobs_log(client, job, connections):
    job.log_queue.put("before")
    answer = read_slowly(
        client,
        f"/api/simulation/queue/{job.id}/log_stream",
        connections,
        parts=4,
        on_part=lambda n: job.log_queue.put(f"live {n}"),
    )
    assert b"data: live 1\n\n" in answer.body
    assert set(answer.held) == {0}


def test_a_jobs_log_stays_hidden_from_others(client, job, other_org_client, _auth_db):
    _, session_local = _auth_db
    colleague = roles._member(session_local, uuid.UUID(job.project_key.split(":")[0]))
    outsider = other_org_client.get(f"/api/simulation/queue/{job.id}/log_stream")
    own_cookies = dict(client.cookies)
    attach_session(client, session_local, colleague)
    same_org = client.get(f"/api/simulation/queue/{job.id}/log_stream")
    client.cookies.update(own_cookies)
    for refused in (outsider, same_org):
        assert refused.status_code == 404
        assert refused.json()["detail"] == f"No solve job with id {job.id}."


def test_the_progress_stream(
    client, owned, api_project, connections, _auth_db, monkeypatch
):
    """Also when the session's stored active project is gone: that pointer is cleared."""
    from sqlalchemy import text

    from routers import chat

    name = api_project("gone")
    assert client.post(f"/api/projects/{name}/activate").status_code == 200
    engine, session_local = _auth_db
    seen = []
    monkeypatch.setattr(chat, "PROGRESS_POLL_SECONDS", 0.01)
    monkeypatch.setattr(chat, "PROGRESS_KEEPALIVE_SECONDS", 0.0)
    monkeypatch.setattr(owned, "detached_monitor_active", lambda *_a: True)
    monkeypatch.setattr(
        chat, "_progress_job_view", lambda job, actor, session: seen.append(actor) or {}
    )
    # A pointer to a project whose row is gone; the database itself would null it.
    with engine.connect() as raw:
        raw.execute(text("PRAGMA foreign_keys=OFF"))
        raw.execute(text("DELETE FROM project_memberships"))
        raw.execute(text("DELETE FROM projects"))
        raw.commit()
        raw.execute(text("PRAGMA foreign_keys=ON"))
    connections.most = connections.held = 0

    def more(n):
        for item in (
            {"tool_use_id": "tu", "line": f"live {n}"},
            {"frame": "job_terminal", "job_id": f"j{n}"},
        ):
            owned.append_detached_progress({**item, "project_uuid": DRAFT})

    more(0)
    answer = read_slowly(
        client,
        f"/api/chat/{owned.session_id}/progress",
        connections,
        parts=6,
        on_part=more,
    )
    assert answer.status == 200 and b"live 1" in answer.body
    assert set(answer.held) == {0} and connections.most == 1
    assert set(seen) == {str(owned.owner_user_id)}
    with session_local() as db:
        assert (
            db.query(SessionRow)
            .filter_by(user_id=uuid.UUID(seen[0]))
            .filter(SessionRow.active_project_id.is_not(None))
            .count()
            == 0
        )


@pytest.mark.parametrize("which", ["simulation", "job"])
def test_a_long_log_does_not_keep_others_waiting(client, job, session_run, which):
    """
    A page asked for at the first line is answered while the stream is open.

    The client reads no further than line 2,000 until then, so a page that needs
    the stream to end is never answered. How many lines pass before it is
    answered depends on the machine, so that is not measured.
    """
    log, url = session_run[0], "/api/simulation/log_stream"
    if which == "job":
        log, url = job.log_queue, f"/api/simulation/queue/{job.id}/log_stream"
    for i in range(4000):
        log.put(f"line {i}")
    lines, in_time = [], []

    async def both() -> None:
        answered = anyio.Event()
        async with anyio.create_task_group() as group:

            async def page() -> None:
                assert (
                    await request_app(client, "/api/simulation/status")
                ).status == 200
                answered.set()

            def line(_n) -> None:
                if not lines:
                    group.start_soon(page)
                lines.append(1)

            async def hold(_answer) -> None:
                if len(lines) == 2000:
                    # Not `fail_after`: a page stuck in a thread cannot be
                    # cancelled, and the stream must go on to let it go.
                    with anyio.move_on_after(10):
                        await answered.wait()
                    in_time.append(answered.is_set())

            await request_app(client, url, parts=4000, on_part=line, on_read=hold)

    client.portal.call(both)
    assert len(lines) == 4000
    assert in_time == [True]


def test_a_long_replay_gives_others_a_turn_between_lines():
    """
    Read without the app around it: the app's middleware gives the loop a turn
    for every line by itself, which would hide a replay that gives none.
    """
    log = sim.BufferedLogQueue()
    for i in range(100):
        log.put(f"line {i}")
    turn, turn_of_line = 0, []

    class Request:
        async def is_disconnected(self) -> bool:
            return False

    async def may_send() -> bool:
        return True

    async def both() -> None:
        async with anyio.create_task_group() as group:

            async def other_work() -> None:
                nonlocal turn
                while True:
                    turn += 1
                    await anyio.sleep(0)

            group.start_soon(other_work)
            async for _frame in log_events(
                Request(),
                log,
                may_send=may_send,
                has_ended=lambda: True,
                done=lambda: None,
            ):
                turn_of_line.append(turn)
            group.cancel_scope.cancel()

    anyio.run(both)
    assert len(turn_of_line) == 100
    assert all(a < b for a, b in zip(turn_of_line, turn_of_line[1:]))
