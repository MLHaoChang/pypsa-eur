# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The browser journeys' server (frontend/scripts/composer-fixture.py) says how it ended."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "frontend/scripts/composer-fixture.py"


@pytest.fixture(scope="module")
def fixture_script():
    spec = importlib.util.spec_from_file_location("_composer_fixture", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _end(code, log):
    """A process that ends with ``code``, started as the script starts the server."""
    with log.open("w") as out:
        return subprocess.run(
            [sys.executable, "-X", "faulthandler", "-c", code], stdout=out, stderr=out
        ).returncode


@pytest.mark.skipif(sys.platform == "win32", reason="signals are POSIX")
def test_a_crash_names_its_signal_and_the_line_it_happened_in(fixture_script, tmp_path):
    log = tmp_path / "backend.log"
    code = _end(
        "print('a request', flush=True)\n"
        "def read_file():\n    import faulthandler; faulthandler._sigsegv()\n"
        "read_file()",
        log,
    )
    told = fixture_script.server_end(code, log)
    assert "SIGSEGV" in told
    assert "in read_file" in told
    assert "a request" not in told  # the trace, not the log before it


@pytest.mark.skipif(sys.platform == "win32", reason="signals are POSIX")
def test_a_kill_without_a_trace_gives_the_signal_and_the_last_lines(
    fixture_script, tmp_path
):
    log = tmp_path / "backend.log"
    code = _end(
        "import os, signal\n"
        "for i in range(100): print('request', i, flush=True)\n"
        "os.kill(os.getpid(), signal.SIGKILL)",
        log,
    )
    told = fixture_script.server_end(code, log)
    assert "SIGKILL" in told
    assert "request 99" in told and "request 1\n" not in told


def test_an_exit_code_is_given_as_a_number(fixture_script, tmp_path):
    log = tmp_path / "backend.log"
    told = fixture_script.server_end(_end("raise SystemExit(3)", log), log)
    assert "exit code 3" in told


def test_the_trace_of_a_child_that_crashed_earlier_is_not_taken_for_the_servers(
    fixture_script, tmp_path
):
    log = tmp_path / "backend.log"
    log.write_text(
        "Fatal Python error: Segmentation fault\nin a child\n"
        + "".join(f"request {i}\n" for i in range(100))
    )
    assert "in a child" not in fixture_script.server_end(3, log)
    assert "in a child" in fixture_script.server_end(-11, log)


def test_the_server_is_started_with_its_crash_trace_on():
    assert 'PYTHONFAULTHANDLER="1"' in SCRIPT.read_text(encoding="utf-8")
