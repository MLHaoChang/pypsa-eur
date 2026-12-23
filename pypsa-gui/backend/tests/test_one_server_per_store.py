"""One server process per project store (owner decision ONE-PROCESS-1).

A second process on the same database or projects folder refuses to start,
before it touches the solve queue. The refusals here come from real second
processes: a lock taken twice inside one process proves nothing. Whole servers
are in `test_one_server_real_processes.py`.
"""

from __future__ import annotations

import errno
import io
import logging
import os
import pathlib
import subprocess
import sys
import threading
import time
import zipfile

import pytest

from harness import durable
from services import app_workers
from tests._server_process import BACKEND

IN_USE = "Another PyPSA Studio server"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    """Each test starts with no lock held and a plain one-worker command line."""
    declared = app_workers._DECLARED
    # Released, not only forgotten: an earlier test may have started the app, and
    # its locks would refuse the next start in this same process.
    app_workers._reset_for_tests()
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    monkeypatch.delenv("UVICORN_RELOAD", raising=False)
    monkeypatch.setattr(app_workers.sys, "argv", ["uvicorn", "main:app"])
    yield
    app_workers._reset_for_tests()
    app_workers._DECLARED = declared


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
            [
                sys.executable,
                "-c",
                _HOLDER.format(
                    backend=str(BACKEND), url=str(url), root=str(root), then=then
                ),
            ],
            stdout=subprocess.PIPE,
            text=True,
            cwd=BACKEND,
        )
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


# ── what counts as the same store ───────────────────────────────────────────


def test_same_database_with_another_projects_folder(tmp_path, hold_elsewhere):
    other = hold_elsewhere(_url(tmp_path / "a.db"), tmp_path / "p1")
    with pytest.raises(app_workers.StoreRefused, match=f"process {other.pid}.*a.db"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p2")


def test_same_projects_folder_with_another_database(tmp_path, hold_elsewhere, caplog):
    """And the refused start gives back the database lock it already took."""
    other = hold_elsewhere(_url(tmp_path / "a.db"), tmp_path / "p")
    with pytest.raises(app_workers.StoreRefused, match="projects folder"):
        app_workers.hold_project_store(_url(tmp_path / "b.db"), tmp_path / "p")
    assert app_workers._HELD == {}
    assert "projects folder" in app_workers.startup_refusal()
    assert "Two servers" not in caplog.text  # refused, so only one runs
    hold_elsewhere(
        _url(tmp_path / "b.db"), tmp_path / "p3"
    )  # another process may have it

    other.kill()
    other.wait()
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert app_workers.startup_refusal() is None


@pytest.mark.parametrize(
    "spelling", ["symlink", "relative", "file_uri", "linked_folder"]
)
def test_one_store_under_another_spelling(
    tmp_path, hold_elsewhere, monkeypatch, spelling
):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.db").touch()
    (tmp_path / "link.db").symlink_to(real / "a.db")
    (tmp_path / "linked").symlink_to(real)
    monkeypatch.chdir(real)
    root = tmp_path / "other"
    url = {
        "symlink": _url(tmp_path / "link.db"),
        "relative": _url("./a.db"),
        "file_uri": _url(f"file:{real / 'a.db'}?cache=shared&uri=true"),
        "linked_folder": _url(tmp_path / "b.db"),
    }[spelling]
    if spelling == "linked_folder":
        root = tmp_path / "linked" / "p"
    hold_elsewhere(_url(real / "a.db"), real / "p")
    with pytest.raises(app_workers.StoreRefused, match=IN_USE):
        app_workers.hold_project_store(url, root)


@pytest.mark.parametrize(
    "url",
    [
        "sqlite+pysqlite:///:memory:",
        "sqlite://",
        "sqlite:///file::memory:?cache=shared&uri=true",
        "sqlite:///file:shared?mode=memory&cache=shared&uri=true",
    ],
)
def test_in_memory_database_takes_no_lock(tmp_path, monkeypatch, url):
    monkeypatch.chdir(tmp_path)
    app_workers.hold_project_store(url, tmp_path / "p")
    assert list(app_workers._HELD) == [
        os.path.realpath(tmp_path / "p" / app_workers.PROJECTS_LOCK_NAME)
    ]


def test_a_second_start_in_one_process_passes(tmp_path):
    """The suite enters the lifespan many times, with one store or several."""
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "b.db"), tmp_path / "q")
    assert len(app_workers._HELD) == 4


def test_a_refused_second_start_keeps_the_lock_of_the_first(tmp_path, hold_elsewhere):
    """It gives back what it took itself, not what this process already held."""
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    held = set(app_workers._HELD)
    hold_elsewhere(_url(tmp_path / "b.db"), tmp_path / "q")
    with pytest.raises(app_workers.StoreRefused, match="projects folder"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "q")
    assert set(app_workers._HELD) == held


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


def _open_files(pid: int) -> list[str]:
    """What the process holds open. A file it closes between the listing and the reading is not held:
    it is left out."""
    links = []
    for fd in pathlib.Path(f"/proc/{pid}/fd").iterdir():
        try:
            links.append(os.readlink(fd))
        except FileNotFoundError:
            pass
    return links


def test_a_child_that_outlives_the_server_does_not_keep_the_lock(
    tmp_path, hold_elsewhere
):
    """The two ways the app starts a child: a tool server's process and a spawn worker."""
    url, root = _url(tmp_path / "a.db"), tmp_path / "p"
    server = hold_elsewhere(url, root, _CHILDREN)
    children = [int(pid) for pid in server.extra]
    try:
        if sys.platform.startswith("linux"):
            for pid in children:
                links = _open_files(pid)
                assert links  # the child was read, and it lives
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
    with pytest.raises(
        app_workers.StoreRefused, match="must support file locks"
    ) as refused:
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert IN_USE not in str(refused.value)
    # What the other callers of `file_lock` get is unchanged.
    with pytest.raises(TimeoutError), durable.file_lock(tmp_path / "x.lock", timeout=0):
        pass


def test_an_unreadable_holder_does_not_change_the_refusal(
    tmp_path, hold_elsewhere, monkeypatch
):
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 0.0)
    hold_elsewhere(_url(tmp_path / "a.db"), tmp_path / "p")
    lock = tmp_path / f".a.db{app_workers.DATABASE_LOCK_SUFFIX}"
    for content in (b"", b"\0\0", b"\xff\xfe", b"not a number"):
        lock.write_bytes(content)
        with pytest.raises(
            app_workers.StoreRefused, match=f"{IN_USE} is already using"
        ):
            app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "q")


def test_a_projects_folder_that_cannot_hold_a_lock(tmp_path):
    (tmp_path / "p").write_text("a file, not a folder")
    with pytest.raises(
        app_workers.StoreRefused, match="Cannot use the projects folder"
    ):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert app_workers._HELD == {}


def test_a_lock_file_that_is_a_link_is_refused(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / app_workers.PROJECTS_LOCK_NAME).symlink_to(tmp_path / "x")
    with pytest.raises(app_workers.StoreRefused, match="a link to another place"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert app_workers._HELD == {}


def test_a_lock_file_that_cannot_be_created_is_refused(tmp_path):
    (tmp_path / "p" / app_workers.PROJECTS_LOCK_NAME).mkdir(parents=True)
    with pytest.raises(app_workers.StoreRefused, match="Cannot create the lock file"):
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


def test_a_blocked_folder_that_turns_out_taken(
    tmp_path, blocked_folder, hold_elsewhere, caplog
):
    hold_elsewhere(_url(tmp_path / "b.db"), tmp_path / "p")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    blocked_folder.set()
    _wait_for(lambda: any(r.levelno == logging.CRITICAL for r in caplog.records))
    assert f"stop this server (process {os.getpid()})" in caplog.text


def test_a_refused_consent_still_starts_and_locks_later(tmp_path, monkeypatch, caplog):
    """`fs_permission` answers requests with the way to allow access."""
    allowed = threading.Event()
    real = os.scandir

    def _denied(path):
        if allowed.is_set():
            return real(path)
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(app_workers.os, "scandir", _denied)
    monkeypatch.setattr(app_workers, "FOLDER_RETRY_S", 0.1)
    monkeypatch.setattr(app_workers.sys, "platform", "linux")
    with pytest.raises(app_workers.StoreRefused, match="Operation not permitted"):
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    monkeypatch.setattr(app_workers.sys, "platform", "darwin")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert "macOS refused access" in caplog.text
    assert len(app_workers._HELD) == 1  # the database
    allowed.set()
    _wait_for(lambda: len(app_workers._HELD) == 2)
    assert caplog.text.count("macOS refused access") == 1


def test_a_folder_taken_while_macos_refused_it_is_reported(
    tmp_path, monkeypatch, hold_elsewhere, caplog
):
    allowed = threading.Event()
    real = os.scandir

    def _denied(path):
        if allowed.is_set():
            return real(path)
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(app_workers.os, "scandir", _denied)
    monkeypatch.setattr(app_workers, "FOLDER_RETRY_S", 0.1)
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 0.2)
    monkeypatch.setattr(app_workers.sys, "platform", "darwin")
    app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    hold_elsewhere(_url(tmp_path / "b.db"), tmp_path / "p")
    allowed.set()
    _wait_for(lambda: any(r.levelno == logging.CRITICAL for r in caplog.records))
    assert "Two servers may be running" in caplog.text


def test_an_unexpected_error_is_a_refusal(tmp_path, monkeypatch):
    def _broken(*_a):
        raise ValueError("unexpected")

    monkeypatch.setattr(app_workers, "_take_file", _broken)
    with pytest.raises(app_workers.StoreRefused, match="Cannot lock .*ValueError"):
        app_workers.hold_project_store("sqlite://", tmp_path / "p")


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_a_lock_file_of_another_user_is_named(tmp_path, monkeypatch, platform):
    """Left by a run as root, say. Not a refused consent, also on macOS."""
    monkeypatch.setattr(app_workers.sys, "platform", platform)
    lock = tmp_path / "p" / app_workers.PROJECTS_LOCK_NAME

    def _chmod(path, mode):
        if str(path) == str(lock):
            raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(durable.os, "chmod", _chmod)
    with pytest.raises(
        app_workers.StoreRefused, match="belongs to another user"
    ) as refused:
        app_workers.hold_project_store(_url(tmp_path / "a.db"), tmp_path / "p")
    assert str(lock) in str(refused.value) and "delete that file" in str(refused.value)
    assert app_workers._HELD == {}


def test_two_starts_waiting_for_one_folder_do_not_accuse_each_other(
    tmp_path, blocked_folder, monkeypatch, caplog
):
    real = durable.file_lock

    def _slow(*args, **kwargs):
        time.sleep(0.1)
        return real(*args, **kwargs)

    monkeypatch.setattr(durable, "file_lock", _slow)
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 0.2)
    for _ in range(2):
        app_workers.hold_project_store("sqlite://", tmp_path / "p")
    caplog.set_level(logging.INFO)
    blocked_folder.set()
    _wait_for(lambda: caplog.text.count("its server lock is taken") == 2)
    assert not [r for r in caplog.records if r.levelno == logging.CRITICAL]


def test_the_holder_is_written_without_touching_the_locked_byte(tmp_path):
    """Windows locks byte 0. A truncated file there makes the next start fail
    before it can wait, and the number must be readable next to the lock."""
    path = tmp_path / "x.lock"
    path.write_bytes(b"\0" + b"4194304".ljust(12) + b"\0\0")
    app_workers._write_pid(str(path))
    assert path.read_bytes() == b"\0" + str(os.getpid()).encode().ljust(12) + b"\0\0"
    assert app_workers._holder_pid(str(path)) == os.getpid()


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
        assert lock not in storage_reconcile._candidate_dirs(
            root, org_segment=org_segment
        )
    bundle = client.get("/api/projects/Beside the lock/bundle")
    assert bundle.status_code == 200
    assert not [
        n
        for n in zipfile.ZipFile(io.BytesIO(bundle.content)).namelist()
        if "server.lock" in n
    ]
    assert lock.is_file()
