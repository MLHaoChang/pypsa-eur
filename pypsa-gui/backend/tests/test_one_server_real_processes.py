"""Whole second servers on one project store (owner decision ONE-PROCESS-1).

Each test starts real `uvicorn` processes, the way an operator does. The rules of
the lock itself are in `test_one_server_per_store.py`.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import time
import uuid

import pytest

from tests._server_process import BACKEND, Server, environment

IN_USE = "Another PyPSA Studio server"


@pytest.fixture
def start(tmp_path):
    servers = []

    def _start(env, *args, **kwargs):
        servers.append(Server(tmp_path, env, *args, **kwargs))
        return servers[-1]

    yield _start
    for server in servers:
        server.close()


def _jobs(tmp_path) -> dict[str, str]:
    with sqlite3.connect(tmp_path / "data" / "pypsa-gui.db") as db:
        return dict(db.execute("SELECT project_id, status FROM solve_jobs"))


def _insert_job(tmp_path, name, status) -> None:
    with sqlite3.connect(tmp_path / "data" / "pypsa-gui.db") as db:
        columns = {row[1]: row for row in db.execute("PRAGMA table_info(solve_jobs)")}
        values = {
            "id": uuid.uuid4().hex,
            "project_id": name,
            "status": status,
            "storage_dir": str(tmp_path / "projects"),
        }
        for column, row in columns.items():
            if row[3] and row[4] is None and column not in values:
                values[column] = (
                    "2026-12-22 00:00:00" if "DATE" in row[2].upper() else 0
                )
        db.execute(
            f"INSERT INTO solve_jobs ({','.join(values)}) "  # noqa: S608 - test columns
            f"VALUES ({','.join('?' * len(values))})",
            list(values.values()),
        )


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


@pytest.mark.parametrize("how", ["--workers", "WEB_CONCURRENCY", "in code"])
def test_several_workers_refuse_to_start(tmp_path, start, how):
    """A count set in code is invisible to `detected()`: only the lock catches it."""
    if how == "--workers":
        server = start(environment(tmp_path), "--workers", "2")
    elif how == "WEB_CONCURRENCY":
        server = start(environment(tmp_path, WEB_CONCURRENCY="2"))
    else:
        server = start(
            environment(tmp_path),
            code="uvicorn.run('main:app', port={port}, workers=2)",
        )
    output = server.wait_refused()
    assert not server.answers()
    assert (
        IN_USE if how == "in code" else "2 worker processes were requested"
    ) in output


def test_reload_keeps_working(tmp_path, start):
    """Uvicorn ignores the worker count under --reload; the new child takes over."""
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    module = app_dir / "reloaded.py"
    module.write_text("from main import app\n")
    env = environment(tmp_path, PYTHONPATH=str(BACKEND))
    server = start(
        env,
        "--workers",
        "2",
        "--reload",
        "--reload-dir",
        str(app_dir),
        target="reloaded:app",
        cwd=app_dir,
    ).wait_up()

    module.write_text(
        "from main import app\n\n\n@app.get('/api/health/again')\n"
        "def again():\n    return 1\n"
    )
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
    result = subprocess.run(
        [sys.executable, "-c", _DESKTOP.format(backend=str(BACKEND))],
        env=env,
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=180,
    )
    line = next(x for x in result.stdout.splitlines() if x.startswith("RESULT"))
    assert line.startswith("RESULT False") and IN_USE in line, result.stderr[-3000:]
    assert server.answers()
