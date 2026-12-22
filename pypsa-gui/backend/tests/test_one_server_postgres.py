"""One server per Postgres database (owner decision ONE-PROCESS-1).

Runs a throwaway cluster from the PostgreSQL server binaries, which GitHub's
Ubuntu runners and the cloud container both carry.
"""

from __future__ import annotations

import glob
import logging
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from services import app_workers, postgres_store_lock
from tests._server_process import BACKEND, Server, environment, free_port


def _binaries() -> str | None:
    found = shutil.which("initdb")
    versions = sorted(
        glob.glob("/usr/lib/postgresql/*/bin/initdb"),
        key=lambda p: int(pathlib.Path(p).parts[4]),
    )
    path = found or (versions[-1] if versions else None)
    return os.path.dirname(path) if path else None


class Cluster:
    def __init__(self, folder: str) -> None:
        self.bin = _binaries()
        self.folder = folder
        self.port = free_port()
        # Postgres refuses to run as root.
        self._as = {"user": "postgres"} if os.geteuid() == 0 else {}
        if self._as:
            shutil.chown(folder, "postgres")
        self._run(
            "initdb", "-D", f"{folder}/data", "-U", "studio", "-A", "trust", "--no-sync"
        )
        self.start()

    def _run(self, program, *args) -> None:
        subprocess.run(
            [f"{self.bin}/{program}", *args],
            check=True,
            cwd="/",
            timeout=60,
            stdout=subprocess.DEVNULL,
            **self._as,
        )

    def start(self, *settings) -> None:
        options = f"-p {self.port} -k {self.folder} -c fsync=off -c listen_addresses=127.0.0.1"
        self._run(
            "pg_ctl",
            "-D",
            f"{self.folder}/data",
            "-w",
            "-l",
            f"{self.folder}/log",
            "-o",
            " ".join([options, *settings]),
            "start",
        )

    def stop(self) -> None:
        self._run(
            "pg_ctl", "-D", f"{self.folder}/data", "-m", "immediate", "-w", "stop"
        )

    def url(self, database="postgres", **query) -> str:
        extra = "?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else ""
        return f"postgresql+psycopg://studio@127.0.0.1:{self.port}/{database}{extra}"

    def sql(self, statement: str):
        engine = create_engine(
            self.url(), poolclass=NullPool, isolation_level="AUTOCOMMIT"
        )
        with engine.connect() as connection:
            result = connection.execute(text(statement))
            return result.scalar() if result.returns_rows else None


@pytest.fixture(scope="module")
def cluster():
    if _binaries() is None:
        if os.environ.get("CI"):
            pytest.fail("no PostgreSQL server binaries on this CI runner")
        pytest.skip("needs the PostgreSQL server binaries (initdb)")
    folder = tempfile.mkdtemp(prefix="studio-pg-")
    pg = Cluster(folder)
    yield pg
    pg.stop()
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    declared = app_workers._DECLARED
    app_workers._reset_for_tests()  # released, not only forgotten
    monkeypatch.setattr(postgres_store_lock, "CHECK_S", 0.2)
    monkeypatch.setattr(postgres_store_lock, "RETRY_S", 0.2)
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 1.0)
    monkeypatch.setattr(app_workers.sys, "argv", ["uvicorn", "main:app"])
    monkeypatch.delenv("WEB_CONCURRENCY", raising=False)
    yield
    app_workers._reset_for_tests()
    app_workers._DECLARED = declared


_HOLDER = """
import sys, time
sys.path.insert(0, {backend!r})
from services import app_workers
app_workers.hold_project_store({url!r}, {root!r})
print('held', flush=True)
time.sleep(120)
"""


@pytest.fixture
def hold_elsewhere(tmp_path):
    procs = []

    def _hold(url):
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                _HOLDER.format(
                    backend=str(BACKEND), url=url, root=str(tmp_path / "elsewhere")
                ),
            ],
            stdout=subprocess.PIPE,
            text=True,
            cwd=BACKEND,
        )
        procs.append(proc)
        assert proc.stdout.readline().strip() == "held"
        return proc

    yield _hold
    for proc in procs:
        proc.kill()
        proc.wait()
        proc.stdout.close()


def _wait_for(condition) -> None:
    deadline = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def _lock_backend(cluster) -> int | None:
    return cluster.sql(
        "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted"
    )


def test_second_server_is_refused_until_the_first_one_dies(
    cluster, tmp_path, hold_elsewhere
):
    """Different projects folders, as on two machines that share a database."""
    other = hold_elsewhere(cluster.url())
    with pytest.raises(
        app_workers.StoreRefused, match="already using the Postgres database"
    ):
        app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    assert app_workers._HELD == {}

    other.kill()
    other.wait()
    started = time.monotonic()
    app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    assert time.monotonic() - started < 1
    app_workers.hold_project_store(
        cluster.url(), tmp_path / "p"
    )  # a second lifespan entry


def test_a_server_that_is_still_stopping_is_waited_for(
    cluster, tmp_path, hold_elsewhere, monkeypatch
):
    monkeypatch.setattr(app_workers, "BUSY_WAIT_S", 20.0)
    other = hold_elsewhere(cluster.url())
    timer = threading.Timer(0.8, other.kill)
    timer.start()
    try:
        app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    finally:
        timer.join()


def test_a_healthy_lock_is_left_alone(cluster, tmp_path, caplog):
    app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    lock = next(v for k, v in app_workers._HELD.items() if k.startswith("postgresql"))
    backend, checks = _lock_backend(cluster), []
    real = lock._still_held
    lock._still_held = lambda: checks.append(real()) or checks[-1]
    _wait_for(lambda: len(checks) >= 3)
    assert set(checks) == {True}
    assert _lock_backend(cluster) == backend
    assert "server lock" not in caplog.text


def test_real_servers_on_postgres(cluster, tmp_path):
    url = cluster.url()
    first = Server(
        tmp_path, environment(tmp_path, data="d1", projects="p1", DATABASE_URL=url)
    )
    second = None
    try:
        first.wait_up()
        second = Server(
            tmp_path, environment(tmp_path, data="d2", projects="p2", DATABASE_URL=url)
        )
        assert "already using the Postgres database" in second.wait_refused()
        assert first.answers()
    finally:
        first.close()
        if second is not None:
            second.close()


def test_another_database_or_schema_is_another_store(cluster, tmp_path, hold_elsewhere):
    cluster.sql("CREATE DATABASE second")
    cluster.sql("CREATE SCHEMA other")
    hold_elsewhere(cluster.url())
    app_workers.hold_project_store(cluster.url("second"), tmp_path / "p")
    app_workers.hold_project_store(
        cluster.url(options="-csearch_path%3Dother"), tmp_path / "p"
    )


def test_an_idle_timeout_on_the_server_does_not_end_the_lock(
    cluster, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        postgres_store_lock, "CHECK_S", 60
    )  # not kept alive by the check
    cluster.sql("ALTER ROLE studio SET idle_in_transaction_session_timeout = '300ms'")
    try:
        app_workers.hold_project_store(cluster.url(), tmp_path / "p")
        backend = _lock_backend(cluster)
        time.sleep(1.2)
        assert backend is not None and _lock_backend(cluster) == backend
    finally:
        cluster.sql("ALTER ROLE studio RESET idle_in_transaction_session_timeout")


def test_a_broken_connection_takes_the_lock_again(cluster, tmp_path, caplog):
    app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    backend = _lock_backend(cluster)
    cluster.sql(f"SELECT pg_terminate_backend({backend})")
    _wait_for(lambda: _lock_backend(cluster) not in (None, backend))
    _wait_for(lambda: "holding the server lock" in caplog.text)
    assert not [r for r in caplog.records if r.levelno == logging.CRITICAL]


def test_a_lock_lost_to_another_server_is_reported(
    cluster, tmp_path, hold_elsewhere, monkeypatch, caplog
):
    monkeypatch.setattr(postgres_store_lock, "OWN_GHOST_S", 0.5)
    app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    lock = next(v for k, v in app_workers._HELD.items() if k.startswith("postgresql"))
    taken = threading.Event()
    real = lock._try_lock
    monkeypatch.setattr(lock, "_try_lock", lambda: real() if taken.wait(10) else None)
    cluster.sql(f"SELECT pg_terminate_backend({_lock_backend(cluster)})")
    hold_elsewhere(cluster.url())
    taken.set()
    _wait_for(lambda: any(r.levelno == logging.CRITICAL for r in caplog.records))
    assert "Two servers are running" in caplog.text
    assert f"stop this server (process {os.getpid()})" in caplog.text


def test_its_own_old_connection_is_not_called_another_server(
    cluster, tmp_path, hold_elsewhere, monkeypatch, caplog
):
    """After a broken connection Postgres may count the old one as alive for a
    while. Another process plays that old connection here."""
    app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    lock = next(v for k, v in app_workers._HELD.items() if k.startswith("postgresql"))
    taken = threading.Event()
    real = lock._try_lock
    monkeypatch.setattr(lock, "_try_lock", lambda: real() if taken.wait(10) else None)
    cluster.sql(f"SELECT pg_terminate_backend({_lock_backend(cluster)})")
    ghost = hold_elsewhere(cluster.url())
    taken.set()
    _wait_for(lambda: caplog.text.count("is still taken") >= 3)
    ghost.kill()
    _wait_for(lambda: "holding the server lock" in caplog.text)
    assert _lock_backend(cluster) is not None
    assert not [r for r in caplog.records if r.levelno == logging.CRITICAL]


def test_a_holder_that_vanished_is_noticed_after_about_a_minute(
    cluster, tmp_path, monkeypatch
):
    monkeypatch.setattr(postgres_store_lock, "CHECK_S", 60)  # leaves the connection
    app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    lock = next(v for k, v in app_workers._HELD.items() if k.startswith("postgresql"))
    settings = [
        lock._connection.execute(text(f"SHOW tcp_keepalives_{name}")).scalar()
        for name in ("idle", "interval", "count")
    ]
    assert settings == ["30", "10", "3"]


def test_a_database_that_starts_later_is_waited_for(cluster, tmp_path, caplog):
    cluster.stop()
    timer = threading.Timer(1.5, cluster.start)
    timer.start()
    try:
        app_workers.hold_project_store(cluster.url(), tmp_path / "p")
    finally:
        timer.join()
    assert caplog.text.count("is not reachable") >= 2


def test_a_database_that_never_starts_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(postgres_store_lock, "UNREACHABLE_WAIT_S", 0.5)
    url = f"postgresql+psycopg://studio:secret-word@127.0.0.1:{free_port()}/postgres"
    with pytest.raises(
        app_workers.StoreRefused, match="Cannot reach the Postgres"
    ) as refused:
        app_workers.hold_project_store(url, tmp_path / "p")
    assert "secret-word" not in str(refused.value)
    assert "postgres on 127.0.0.1" in str(refused.value)
    assert "password and database name in DATABASE_URL" in str(refused.value)
    assert "Another PyPSA Studio server" not in str(refused.value)


def test_a_database_that_fails_is_not_called_in_use(cluster, tmp_path, monkeypatch):
    monkeypatch.setattr(postgres_store_lock, "UNREACHABLE_WAIT_S", 0.5)
    monkeypatch.setattr(postgres_store_lock, "_LOCK", text("SELECT no_such_function()"))
    with pytest.raises(app_workers.StoreRefused, match="Cannot reach the Postgres"):
        app_workers.hold_project_store(cluster.url(), tmp_path / "p")


class SilentProxy:
    """Forwards to Postgres until frozen; then it stays connected and says nothing."""

    def __init__(self, port: int) -> None:
        self.frozen = threading.Event()
        self._target = port
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._server.accept()
            except OSError:
                return
            upstream = socket.create_connection(("127.0.0.1", self._target))
            for a, b in ((client, upstream), (upstream, client)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()

    def _pump(self, source, sink) -> None:
        try:
            while data := source.recv(65536):
                if self.frozen.is_set():
                    continue
                sink.sendall(data)
        except OSError:
            pass

    def close(self) -> None:
        self._server.close()


def test_a_connection_that_goes_silent_is_noticed(
    cluster, tmp_path, hold_elsewhere, monkeypatch, caplog
):
    monkeypatch.setattr(postgres_store_lock, "ANSWER_S", 0.5)
    monkeypatch.setattr(postgres_store_lock, "OWN_GHOST_S", 0.5)
    proxy = SilentProxy(cluster.port)
    direct = cluster.url()
    try:
        app_workers.hold_project_store(
            direct.replace(str(cluster.port), str(proxy.port)), tmp_path / "p"
        )
        proxy.frozen.set()
        _wait_for(lambda: "lost the server lock" in caplog.text)
        # The database gives up on the vanished peer, and another server gets the lock.
        cluster.sql(f"SELECT pg_terminate_backend({_lock_backend(cluster)})")
        hold_elsewhere(direct)
        proxy.frozen.clear()
        _wait_for(lambda: any(r.levelno == logging.CRITICAL for r in caplog.records))
    finally:
        proxy.close()
