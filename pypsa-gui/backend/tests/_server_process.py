"""Start real API server processes on a throwaway project store."""

from __future__ import annotations

import os
import pathlib
import signal
import socket
import subprocess
import sys
import time
import urllib.request

BACKEND = pathlib.Path(__file__).resolve().parents[1]
BOOT_S = 120
REFUSED_S = 60


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def environment(tmp_path, *, data="data", projects="projects", **extra) -> dict:
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "DATABASE_URL",
            "WEB_CONCURRENCY",
            "UVICORN_WORKERS",
            "UVICORN_RELOAD",
            "PYTEST_CURRENT_TEST",
        )
    }
    for name in ("LEGACY_ROOT", "FLAT_PROJECTS_ROOT"):
        env[name] = str(tmp_path / data / name.lower())
    env.update(
        PYPSAGUI_LOCAL_MODE="1",
        PYPSAGUI_APP_DATA_DIR=str(tmp_path / data),
        PROJECTS_ROOT=str(tmp_path / projects),
        # An explicit URL, so a developer's `.env` can never supply another one.
        DATABASE_URL=f"sqlite+pysqlite:///{tmp_path / data / 'pypsa-gui.db'}",
        PYTHONUNBUFFERED="1",
    )
    env.update(extra)
    return env


class Server:
    """`python -m uvicorn main:app`, with its output in a file."""

    def __init__(
        self, tmp_path, env, *args, target="main:app", cwd=BACKEND, code=None
    ) -> None:
        self.port = free_port()
        self.log = tmp_path / f"server-{self.port}.log"
        command = (
            ["-c", "import uvicorn; " + code.format(port=self.port)]
            if code
            else [
                "-m",
                "uvicorn",
                target,
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                *args,
            ]
        )
        with self.log.open("w") as out:
            self.proc = subprocess.Popen(
                [sys.executable, *command],
                cwd=cwd,
                env=env,
                stdout=out,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

    def output(self) -> str:
        return self.log.read_text(errors="replace")

    def answers(self) -> bool:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(
                f"http://127.0.0.1:{self.port}/api/health", timeout=2
            ) as reply:
                return reply.status == 200
        except OSError:
            return False

    def wait_up(self) -> Server:
        deadline = time.monotonic() + BOOT_S
        while time.monotonic() < deadline:
            if self.answers():
                return self
            assert self.proc.poll() is None, self.output()
            time.sleep(0.1)
        raise AssertionError(f"the server did not start:\n{self.output()}")

    def wait_refused(self) -> str:
        """The output of a server that stopped by itself."""
        try:
            self.proc.wait(REFUSED_S)
        except subprocess.TimeoutExpired:
            raise AssertionError(f"the server did not stop:\n{self.output()}") from None
        return self.output()

    def kill(self, sig=signal.SIGKILL) -> None:
        """Only the server process: what it started stays alive."""
        self.proc.send_signal(sig)
        self.proc.wait(30)

    def close(self) -> None:
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.proc.wait(30)
