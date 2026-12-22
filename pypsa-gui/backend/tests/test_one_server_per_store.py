"""One server process per project store (owner decision ONE-PROCESS-1).

A second process on the same database or projects folder refuses to start,
before it touches the solve queue. The refusals here come from real second
processes: a lock taken twice inside one process proves nothing.
"""
from __future__ import annotations

import errno
import io
import logging
import os
import pathlib
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zipfile

import pytest

from harness import durable
from services import app_workers
from tests._server_process import BACKEND, Server, environment

IN_USE = "Another PyPSA Studio server"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    """Each test starts with no lock held and a plain one-worker command line."""
    held = dict(app_workers._HELD)
    declared = app_workers._DECLARED
    app_workers._HELD.clear()
    app_workers._DECLARED = None
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    monkeypatch.delenv("UVICORN_RELOAD", raising=False)
    monkeypatch.setattr(app_workers.sys, "argv", ["uvicorn", "main:app"])
    yield
    app_workers._reset_for_tests()
    app_workers._HELD.update(held)
    app_workers._DECLARED = declared


@pytest.fixture
def start(tmp_path):
    servers = []

    def _start(env, *args, **kwargs):
        servers.append(Server(tmp_path, env, *args, **kwargs))
        return servers[-1]

    yield _start
    for server in servers:
        server.close()


def _url(path) -> str:
    return f"sqlite+pysqlite:///{path}"


_HOLDER = """
import sys, time
sys.path.insert(0, {backend!r})
from services import app_workers
app_workers.hold_project_store({url!r}, {root!r})
{then}
print('held', flush=True)
time.sleep(120)
"""


@pytest.fixture
def hold_elsewhere():
    """Another live process that holds a store."""
    procs = []

    def _hold(url, root, then=""):
        proc = subprocess.Popen(
            [sys.executable, "-c", _HOLDER.format(
                backend=str(BACKEND), url=str(url), root=str(root), then=then)],
            stdout=subprocess.PIPE, text=True, cwd=BACKEND)
        procs.append(proc)
        line = proc.stdout.readline().split()
        assert line and line[-1] == "held"
        proc.extra = line[:-1]
        return proc

    yield _hold
    for proc in procs:
        proc.kill()
        proc.wait()
        proc.stdout.close()


# ── real servers ────────────────────────────────────────────────────────────


def _jobs(tmp_path) -> dict[str, str]:
    with sqlite3.connect(tmp_path / "data" / "pypsa-gui.db") as db:
        return dict(db.execute("SELECT project_id, status FROM solve_jobs"))


def _insert_job(tmp_path, name, status) -> None:
    with sqlite3.connect(tmp_path / "data" / "pypsa-gui.db") as db:
        columns = {row[1]: row for row in db.execute("PRAGMA table_info(solve_jobs)")}
        values = {"id": uuid.uuid4().hex, "project_id": name, "status": status,
                  "storage_dir": str(tmp_path / "projects")}
        for column, row in columns.items():
            if row[3] and row[4] is None and column not in values:
                values[column] = "2026-12-22 00:00:00" if "DATE" in row[2].upper() else 0
        db.execute(f"INSERT INTO solve_jobs ({','.join(values)}) "  # noqa: S608 - test columns
                   f"VALUES ({','.join('?' * len(values))})", list(values.values()))


def test_second_server_is_refused_and_leaves_the_queue_alone(tmp_path, start):
    """Starts on an empty machine: neither folder exists before the first server."""
    env = environment(tmp_path)
    first = start(env).wait_up()
    _insert_job(tmp_path, "running-job", "running")

    second = start(env)
    output = second.wait_refused()

    assert second.proc.returncode not in (0, None)
    assert IN_USE in output and f"(process {first.proc.pid})" in output
    assert "Stop the other server" in output
    assert _jobs(tmp_path) == {"running-job": "running"}
    assert first.answers()

    # A crash, then a restart at once: it starts, and recovers the queue.
    first.kill()
    start(env).wait_up()
    assert _jobs(tmp_path) == {"running-job": "interrupted"}


@pytest.mark.parametrize("how", ["--workers", "WEB_CONCURRENCY", "UVICORN_WORKERS"])
def test_several_workers_refuse_to_start(tmp_path, start, how):
    """UVICORN_WORKERS is invisible to `detected()`: only the lock catches it."""
    if how == "--workers":
        server = start(environment(tmp_path), "--workers", "2")
    else:
        server = start(environment(tmp_path, **{how: "2"}))
    output = server.wait_refused()
    assert not server.answers()
    assert (IN_USE if how == "UVICORN_WORKERS" else "2 worker processes were requested") in output


def test_reload_keeps_working(tmp_path, start):
    """uvicorn ignores the worker count under --reload; the new child takes over."""
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    module = app_dir / "reloaded.py"
    module.write_text("from main import app\n")
    env = environment(tmp_path, PYTHONPATH=str(BACKEND))
    server = start(env, "--workers", "2", "--reload", "--reload-dir", str(app_dir),
                   target="reloaded:app", cwd=app_dir).wait_up()

    module.write_text("from main import app\n\n\n@app.get('/api/health/again')\n"
                      "def again():\n    return 1\n")
    deadline = time.monotonic() + 90
    while server.output().count("Application startup complete") < 2:
        assert time.monotonic() < deadline, server.output()
        time.sleep(0.2)
    server.wait_up()
    assert IN_USE not in server.output()


_DESKTOP = """
import os, sys
sys.path.insert(0, {backend!r})
from desktop import launcher
sock = launcher.bind_socket()
os.environ.update(launcher.build_environment(sock.getsockname()[1], None))
import main
server = launcher.DesktopServer(main.app, sock)
server.start()
up = server.wait_healthy(90)
from services import app_workers
print('RESULT', up, app_workers.startup_refusal(), flush=True)
os._exit(0)
"""


def test_desktop_app_next_to_a_running_server(tmp_path, start):
    env = environment(tmp_path)
    server = start(env).wait_up()
    result = subprocess.run([sys.executable, "-c", _DESKTOP.format(backend=str(BACKEND))],
                            env=env, cwd=BACKEND, capture_output=True, text=True, timeout=180)
    line = next(x for x in result.stdout.splitlines() if x.startswith("RESULT"))
    assert line.startswith("RESULT False") and IN_USE in line, result.stderr[-3000:]
    assert server.answers()


# ── what counts as the same store ───────────────────────────────────────────


def test_same_database_with_another_projects_folder(tmp_path, hold_elsewhere):
    other = hold_elsewhere(_url(tmp_path / "a.db"), tmp_path / "p1")
    with pytest.raises(app_workers.StoreRefused, match=f"process {other.pid}.*a.db"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p2")


def test_same_projects_folder_with_another_database(tmp_path, hold_elsewhere):
    """And the refused start gives back the database lock it already took."""
    other = hold_elsewhere(_url(tmp_path / "a.db"), tmp_path / "p")
    with pytest.raises(app_workers.StoreRefused, match="projects folder"):
        app_workers.hold_project_store(_url(tmp_path / "b.db"), tmp_path / "p")
    assert app_workers._HELD == {}
    assert "projects folder" in app_workers.startup_refusal()
    hold_elsewhere(_url(tmp_path / "b.db"), tmp_path / "p3")  # another process may have it

    other.kill()
    other.wait()
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert app_workers.startup_refusal() is None


@pytest.mark.parametrize("spelling", ["symlink", "relative", "file_uri", "linked_folder"])
def test_one_store_under_another_spelling(tmp_path, hold_elsewhere, monkeypatch, spelling):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.db").touch()
    (tmp_path / "link.db").symlink_to(real / "a.db")
    (tmp_path / "linked").symlink_to(real)
    monkeypatch.chdir(real)
    root = tmp_path / "other"
    url = {"symlink": _url(tmp_path / "link.db"), "relative": _url("./a.db"),
           "file_uri": _url(f"file:{real / 'a.db'}?cache=shared&uri=true"),
           "linked_folder": _url(tmp_path / "b.db")}[spelling]
    if spelling == "linked_folder":
        root = tmp_path / "linked" / "p"
    hold_elsewhere(_url(real / "a.db"), real / "p")
    with pytest.raises(app_workers.StoreRefused, match=IN_USE):
        app_workers.hold_project_store(url, root)


@pytest.mark.parametrize("url", [
    "sqlite+pysqlite:///:memory:", "sqlite://", "sqlite:///file::memory:?cache=shared&uri=true",
    "sqlite:///file:shared?mode=memory&cache=shared&uri=true",
])
def test_in_memory_database_takes_no_lock(tmp_path, monkeypatch, url):
    monkeypatch.chdir(tmp_path)
    app_workers.hold_project_store(url, tmp_path / "p")
    assert list(app_workers._HELD) == [
        os.path.realpath(tmp_path / "p" / app_workers.PROJECTS_LOCK_NAME)]


def test_a_second_start_in_one_process_passes(tmp_path):
    """The suite enters the lifespan many times, with one store or several."""
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "b.db"), tmp_path / "q")
    assert len(app_workers._HELD) == 4


def test_lock_files_do_not_collide_with_a_durable_store(tmp_path):
    (tmp_path / "p").mkdir()
    app_workers.hold_store_lock(tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "p" / "worker"), tmp_path / "p")
    assert len(app_workers._HELD) == 3


# ── a dead server gives the store back at once ──────────────────────────────

_CHILDREN = """
from harness.mcp_client import ServerConfig, _StdioConnection
import multiprocessing
tool = _StdioConnection(ServerConfig('t', 'stdio', command='sleep', args=('120',)))
worker = multiprocessing.get_context('spawn').Process(target=time.sleep, args=(120,))
worker.start()
print(tool.proc.pid, worker.pid, end=' ')
"""


def test_a_child_that_outlives_the_server_does_not_keep_the_lock(tmp_path, hold_elsewhere):
    """The two ways the app starts a child: a tool server's process and a spawn worker."""
    url, root = _url(tmp_path / "a.db"), tmp_path / "p"
    server = hold_elsewhere(url, root, _CHILDREN)
    children = [int(pid) for pid in server.extra]
    try:
        if sys.platform.startswith("linux"):
            for pid in children:
                links = [os.readlink(fd) for fd in pathlib.Path(f"/proc/{pid}/fd").iterdir()
                         if fd.is_symlink()]
                assert not [link for link in links if "studio-server.lock" in link]
        server.kill()
        server.wait()
        for pid in children[:1]:
            os.kill(pid, 0)  # still alive
        started = time.monotonic()
        app_workers.hold_project_store(url, root)
        assert time.monotonic() - started < 2
    finally:
        for pid in children:
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass


def test_a_server_that_is_still_stopping_is_waited_for(tmp_path, hold_elsewhere):
    url, root = _url(tmp_path / "a.db"), tmp_path / "p"
    server = hold_elsewhere(url, root)
    threading.Timer(1.0, server.kill).start()
    app_workers.hold_project_store(url, root)


# ── the lock cannot be taken for another reason ─────────────────────────────


def test_a_disk_without_file_locks_has_its_own_message(tmp_path, monkeypatch):
    fcntl = pytest.importorskip("fcntl")
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 0.0)

    def _no_locks(*_a):
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", _no_locks)
    with pytest.raises(app_workers.StoreRefused, match="must support file locks") as refused:
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert IN_USE not in str(refused.value)
    # What the other callers of `file_lock` get is unchanged.
    with pytest.raises(TimeoutError), durable.file_lock(tmp_path / "x.lock", timeout=0):
        pass


def test_an_unreadable_holder_does_not_change_the_refusal(tmp_path, hold_elsewhere, monkeypatch):
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 0.0)
    hold_elsewhere(_url(tmp_path / "a.db"), tmp_path / "p")
    lock = tmp_path / f".a.db{app_workers.DATABASE_LOCK_SUFFIX}"
    for content in (b"", b"\0\0", b"\xff\xfe", b"not a number"):
        lock.write_bytes(content)
        with pytest.raises(app_workers.StoreRefused, match=f"{IN_USE} is already using"):
            app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "q")


def test_a_projects_folder_that_cannot_hold_a_lock(tmp_path):
    (tmp_path / "p").write_text("a file, not a folder")
    with pytest.raises(app_workers.StoreRefused, match="Cannot create a lock file"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert app_workers._HELD == {}


# ── the macOS consent dialog blocks the first read of the folder ────────────


@pytest.fixture
def blocked_folder(monkeypatch):
    gate = threading.Event()
    real = os.scandir

    def _scandir(path):
        gate.wait(30)
        return real(path)

    monkeypatch.setattr(app_workers.os, "scandir", _scandir)
    monkeypatch.setattr(app_workers, "FOLDER_WAIT_S", 0.2)
    yield gate
    gate.set()


def _wait_for(condition) -> None:
    deadline = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_a_blocked_folder_is_locked_once_it_answers(tmp_path, blocked_folder, caplog):
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert "did not answer" in caplog.text
    assert len(app_workers._HELD) == 1  # the database
    blocked_folder.set()
    _wait_for(lambda: len(app_workers._HELD) == 2)


def test_a_blocked_folder_that_turns_out_taken(tmp_path, blocked_folder, hold_elsewhere, caplog):
    hold_elsewhere(_url(tmp_path / "b.db"), tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    blocked_folder.set()
    _wait_for(lambda: any(r.levelno == logging.CRITICAL for r in caplog.records))
    assert f"stop this server (process {os.getpid()})" in caplog.text


def test_a_refused_consent_still_starts(tmp_path, monkeypatch, caplog):
    """`fs_permission` answers requests with the way to allow access."""
    def _denied(_path):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(app_workers.os, "scandir", _denied)
    monkeypatch.setattr(app_workers.sys, "platform", "linux")
    with pytest.raises(app_workers.StoreRefused, match="Operation not permitted"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    monkeypatch.setattr(app_workers.sys, "platform", "darwin")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert "macOS refused access" in caplog.text


# ── the lock file is not a project ──────────────────────────────────────────


def test_the_lock_file_is_never_a_project(client):
    from services import legacy_import, legacy_migrate, storage_reconcile
    from settings import get_settings

    root = pathlib.Path(get_settings().projects_root)
    app_workers.hold_project_store("sqlite://", root)
    lock = root / app_workers.PROJECTS_LOCK_NAME

    for name in ("Beside the lock", app_workers.PROJECTS_LOCK_NAME.strip(".")):
        created = client.post(f"/api/projects/{name}")
        assert created.status_code == 200, created.text
    listed = client.get("/api/projects/").json()
    names = {row["name"] for row in listed}
    assert {"Beside the lock", app_workers.PROJECTS_LOCK_NAME.strip(".")} <= names
    assert app_workers.PROJECTS_LOCK_NAME not in names

    assert lock.name not in legacy_migrate._scan_legacy_entries()
    assert lock.name not in {p.dir_name for p in legacy_import.inventory(root)}
    for org_segment in (True, False):
        assert lock not in storage_reconcile._candidate_dirs(root, org_segment=org_segment)
    bundle = client.get("/api/projects/Beside the lock/bundle")
    assert bundle.status_code == 200
    assert not [n for n in zipfile.ZipFile(io.BytesIO(bundle.content)).namelist()
                if "server.lock" in n]
    assert lock.is_file()
