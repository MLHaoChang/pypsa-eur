"""Regression tests for the opt-in rule mutation runner."""

from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parents[3]
RUNNER = REPO / "pypsa-gui/backend/tools/rule_check.py"
SPEC = importlib.util.spec_from_file_location("rule_check", RUNNER)
rule_check = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = rule_check
SPEC.loader.exec_module(rule_check)


def test_python_mutants_and_formula_swaps_are_reported_in_fair_order():
    src = """def compute(x, y):
    if x > 2:
        return x + y * 2
    return x
"""
    changes = list(rule_check.python_changes(src, {2, 3}))
    assert changes
    assert any("if False" in c.after for c in changes)
    assert changes[0].kind == "guard"
    assert len({c.line for c in changes[:3]}) > 1
    assert any("x - y" in c.after or "x + y / 2" in c.after for c in changes)
    assert all(src != c.source for c in changes)


def test_utf16_site_offsets_are_applied_without_corrupting_non_ascii():
    src = "const label = '🌍';\nif (ready) return;\n"
    rec = {"line": 2, "kind": "guard", "start": 20, "end": 30, "text": "if (false)"}
    assert rule_check.apply_site(src, rec, "if (false)") == src.replace(
        "if (ready)", "if (false)", 1
    )


def test_vitest_uses_mapped_paths_and_reports_actual_failed_case(tmp_path, monkeypatch):
    captured = {}

    def run(command, cwd, timeout, env=None, lock=None):
        captured["command"] = command
        report = Path(command[command.index("--outputFile") + 1])
        report.write_text(
            json.dumps(
                {
                    "testResults": [
                        {
                            "assertionResults": [
                                {
                                    "status": "failed",
                                    "ancestorTitles": ["rule sites"],
                                    "title": "flips a guard",
                                }
                            ]
                        }
                    ]
                }
            )
        )
        return "FAIL", "vitest failed", ""

    monkeypatch.setattr(rule_check, "_run_group", run)
    status, output, failed_case = rule_check._run_tests(
        Path("/repo"), "vitest", ["src/rule.test.ts"], 5
    )
    assert status == "FAIL"
    assert failed_case == "rule sites > flips a guard"
    command = captured["command"]
    assert command[command.index("--bail") + 1] == "1"
    assert "--no-cache" in command
    assert command[-1] == "src/rule.test.ts"


def test_lock_recovery_restores_exact_bytes_after_dead_process(tmp_path):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    original = b"value = 'caf\xc3\xa9'\r\n"
    source.write_bytes(original)
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    state = repo / ".git/rule-check"
    state.mkdir(parents=True)
    backup = state / "source.original"
    backup.write_bytes(original)
    (state / "state.json").write_text(
        json.dumps(
            {
                "pid": 99999999,
                "source": "src.py",
                "backup": "source.original",
                "mutated_sha256": hashlib.sha256(b"value = 'mutated'\r\n").hexdigest(),
            }
        )
    )
    source.write_bytes(b"value = 'mutated'\r\n")
    assert rule_check.recover_stale(repo) is True
    assert source.read_bytes() == original
    assert state.exists()
    assert not (state / "state.json").exists()
    assert not backup.exists()
    assert (state / "lock").exists()


def test_set_source_refuses_hidden_or_filter_converted_bytes_without_writing(tmp_path):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    original = b"value = 1\n"
    source.write_bytes(original)
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    dirty = b"value = 2\r\n"
    source.write_bytes(dirty)
    lock = rule_check.SourceLock(repo, source)
    lock.acquire()
    try:
        with pytest.raises(RuntimeError, match="bytes do not match committed HEAD"):
            lock.set_source(source)
        assert source.read_bytes() == dirty
        assert not lock.backup.exists()
    finally:
        lock.release()


def test_persistent_flock_rejects_concurrent_owner_and_state_less_recovery(tmp_path):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    source.write_text("value = 1\n")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    first = rule_check.SourceLock(repo, source)
    first.acquire()
    lock_file = first.directory / "lock"
    inode = lock_file.stat().st_ino
    contender = rule_check.SourceLock(repo, source)
    try:
        with pytest.raises(RuntimeError, match="another rule-check run"):
            contender.acquire()
    finally:
        first.release()
        contender.release()
    assert lock_file.exists()
    assert lock_file.stat().st_ino == inode
    assert rule_check.recover_stale(repo) is False
    assert lock_file.exists()


def test_refused_stale_recovery_keeps_backup_and_manifest(tmp_path):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    original = b"value = 1\n"
    source.write_bytes(original)
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    state_dir = repo / ".git/rule-check"
    state_dir.mkdir()
    backup = state_dir / "source.original"
    backup.write_bytes(original)
    state_file = state_dir / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "pid": 99999999,
                "source": "src.py",
                "backup": backup.name,
                "mutated_sha256": hashlib.sha256(b"expected mutant\n").hexdigest(),
            }
        )
    )
    dirty = b"uncontrolled edit\n"
    source.write_bytes(dirty)
    contender = rule_check.SourceLock(repo, source)
    with pytest.raises(RuntimeError, match="changed outside rule-check"):
        contender.acquire()
    assert source.read_bytes() == dirty
    assert backup.read_bytes() == original
    assert state_file.exists()


@pytest.mark.parametrize("missing", ["source", "backup", "symlink"])
def test_stale_recovery_requires_regular_source_and_backup(tmp_path, missing):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    original = b"value = 1\n"
    source.write_bytes(original)
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    state_dir = repo / ".git/rule-check"
    state_dir.mkdir()
    backup = state_dir / "source.original"
    backup.write_bytes(original)
    state_file = state_dir / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "pid": 99999999,
                "source": "src.py",
                "backup": backup.name,
                "mutated_sha256": hashlib.sha256(b"mutated\n").hexdigest(),
            }
        )
    )
    if missing == "source":
        source.unlink()
    else:
        source.write_bytes(b"mutated\n")
        if missing == "backup":
            backup.unlink()
        else:
            source.unlink()
            source.symlink_to(repo / "outside.py")
    with pytest.raises(RuntimeError, match="source or backup is missing or unsafe"):
        rule_check.recover_stale(repo)
    assert state_file.exists()
    if missing == "source":
        assert backup.read_bytes() == original
    elif missing == "backup":
        assert source.read_bytes() == b"mutated\n"
    else:
        assert source.is_symlink()


def test_dirty_tree_is_refused_and_does_not_mutate(tmp_path):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    source.write_text("x = 1\n")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    source.write_text("x = 2\n")
    result = subprocess.run(
        [sys.executable, str(RUNNER), "--base", "HEAD", "src.py"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert source.read_text() == "x = 2\n"


def test_changed_lines_are_from_merge_base_to_head_not_worktree(tmp_path):
    repo = _repo(tmp_path)
    source = repo / "src.py"
    source.write_text("a = 1\nb = 1\nc = 1\n")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "base")
    source.write_text("a = 1\nb = 2\nc = 1\n")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-m", "change")
    source.write_text("a = 1\nb = 2\nc = 3\n")
    assert rule_check.changed_lines_for(repo, "src.py", "HEAD~1") == {2}


def test_cli_reports_survivor_and_unmapped_in_tmp_repository(tmp_path):
    repo = _repo(tmp_path)
    (repo / "pypsa-gui/backend/tests").mkdir(parents=True)
    source = repo / "pypsa-gui/backend/services"
    source.mkdir(parents=True)
    code = source / "sample.py"
    code.write_text(
        "def allowed(x):\n    if x > 0:\n        return True\n    return False\n"
    )
    test = repo / "pypsa-gui/backend/tests/test_sample.py"
    test.write_text(
        "from services.sample import allowed\ndef test_rule(): assert allowed(1)\n"
    )
    untested = source / "unmapped.py"
    untested.write_text(
        "def f(x):\n    if x > 0:\n        return True\n    return False\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    code.write_text(
        "def allowed(x):\n    if x >= 0:\n        return True\n    return False\n"
    )
    untested.write_text(
        "def f(x):\n    if x >= 0:\n        return True\n    return False\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "change")
    result = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            "--base",
            "HEAD~1",
            "--max",
            "20",
            "pypsa-gui/backend/services/sample.py",
            "pypsa-gui/backend/services/unmapped.py",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "SURVIVED" in result.stdout
    assert "without mapped tests" in result.stdout
    assert code.read_bytes().endswith(b"return False\n")
    assert (repo / ".git/rule-check/lock").exists()
    assert not (repo / ".git/rule-check/state.json").exists()


def test_capped_changes_are_reported_as_left_out(tmp_path):
    repo = _repo(tmp_path)
    tests = repo / "pypsa-gui/backend/tests"
    tests.mkdir(parents=True)
    (tests / "test_x.py").write_text("def test_x(): pass\n")
    source = repo / "pypsa-gui/backend/services/x.py"
    source.parent.mkdir(parents=True)
    source.write_text(
        "def f(x):\n    if x > 0 and x < 4:\n        return x * 2\n    return 0\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    source.write_text(source.read_text().replace("x > 0", "x >= 0"))
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "change")
    result = subprocess.run(
        [
            sys.executable,
            str(RUNNER),
            "--base",
            "HEAD~1",
            "--max",
            "1",
            "pypsa-gui/backend/services/x.py",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "left out by cap" in result.stdout


@pytest.mark.parametrize("stop_signal", [signal.SIGINT, signal.SIGTERM])
def test_signal_during_mutant_restores_source_and_kills_process_group(
    tmp_path, stop_signal
):
    repo = _repo(tmp_path)
    tests = repo / "pypsa-gui/backend/tests"
    tests.mkdir(parents=True)
    marker = tmp_path.parent / f"{tmp_path.name}-child.pid"
    source = repo / "pypsa-gui/backend/services/x.py"
    (tests / "test_x.py").write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        f"src = Path({str(source)!r})\n"
        "if 'x > 0' in src.read_text():\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"    open({str(marker)!r}, 'w').write(str(p.pid))\n"
        "    time.sleep(60)\n"
        "def test_mutant_probe(): pass\n"
    )
    source.parent.mkdir(parents=True)
    original = b"def f(x):\r\n    return x > 0\r\n"
    source.write_bytes(original)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    source.write_bytes(b"def f(x):\r\n    return x >= 0\r\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "change")
    before_run = source.read_bytes()
    proc = subprocess.Popen(
        [
            sys.executable,
            str(RUNNER),
            "--base",
            "HEAD~1",
            "--minutes",
            "3",
            "pypsa-gui/backend/services/x.py",
        ],
        cwd=repo,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.time() + 60
    while not marker.exists() and proc.poll() is None and time.time() < deadline:
        time.sleep(0.05)
    assert marker.exists(), proc.communicate(timeout=5)
    child_pid = int(marker.read_text())
    proc.send_signal(stop_signal)
    stdout, stderr = proc.communicate(timeout=10)
    assert proc.returncode == 1, (stdout, stderr)
    assert source.read_bytes() == before_run
    try:
        os.kill(child_pid, 0)
    except ProcessLookupError:
        pass
    else:
        # The container may retain a killed orphan as a zombie until init reaps it.
        status = Path(f"/proc/{child_pid}/stat")
        assert status.exists() and status.read_text().split()[2] == "Z"


def test_hard_kill_recovers_head_bytes_and_kills_test_group(tmp_path):
    repo = _repo(tmp_path)
    tests = repo / "pypsa-gui/backend/tests"
    tests.mkdir(parents=True)
    marker = tmp_path.parent / f"{tmp_path.name}-hard-child.pid"
    source = repo / "pypsa-gui/backend/services/x.py"
    source.parent.mkdir(parents=True)
    source.write_text("def f(x):\n    return x > 0\n")
    test = tests / "test_x.py"
    test.write_text(
        "import subprocess, sys, time\nfrom pathlib import Path\n"
        f"src=Path({str(source)!r})\n"
        "if 'x > 0' in src.read_text():\n"
        "    p=subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"    open({str(marker)!r}, 'w').write(str(p.pid))\n"
        "    time.sleep(60)\n"
        "def test_mutant_probe(): pass\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    source.write_text("def f(x):\n    return x >= 0\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "change")
    before_run = source.read_bytes()
    proc = subprocess.Popen(
        [
            sys.executable,
            str(RUNNER),
            "--base",
            "HEAD~1",
            "--minutes",
            "3",
            "pypsa-gui/backend/services/x.py",
        ],
        cwd=repo,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 60
    while not marker.exists() and proc.poll() is None and time.time() < deadline:
        time.sleep(0.05)
    assert marker.exists(), proc.communicate(timeout=5)
    child_pid = int(marker.read_text())
    proc.kill()
    proc.wait(timeout=5)
    assert rule_check.recover_stale(repo)
    assert source.read_bytes() == before_run
    try:
        os.kill(child_pid, 0)
    except ProcessLookupError:
        pass
    else:
        status = Path(f"/proc/{child_pid}/stat")
        assert status.exists() and status.read_text().split()[2] == "Z"


def test_sigkill_before_child_journal_never_starts_test_process(tmp_path):
    registration = tmp_path.parent / f"{tmp_path.name}-registered.pid"
    target_started = tmp_path.parent / f"{tmp_path.name}-target-started"
    target = tmp_path / "target.py"
    target.write_text(
        "import time\n"
        f"open({str(target_started)!r}, 'w').write('started')\n"
        "time.sleep(60)\n"
    )
    parent_code = f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {str(RUNNER.parent)!r})
import rule_check
class Gate:
    def set_child(self, pid):
        if pid:
            marker = Path({str(registration)!r})
            temporary = marker.with_suffix('.tmp')
            temporary.write_text(str(pid))
            temporary.replace(marker)
            time.sleep(60)
rule_check._run_group([sys.executable, {str(target)!r}], Path({str(tmp_path)!r}), 60, lock=Gate())
"""
    parent = subprocess.Popen(
        [sys.executable, "-c", parent_code],
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.time() + 15
    while (
        not registration.exists() and parent.poll() is None and time.time() < deadline
    ):
        time.sleep(0.02)
    assert registration.exists()
    child_pid = int(registration.read_text())
    parent.kill()
    parent.wait(timeout=5)
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    assert not target_started.exists()
    try:
        os.kill(child_pid, 0)
    except ProcessLookupError:
        pass
    else:
        status = Path(f"/proc/{child_pid}/stat")
        assert status.exists() and status.read_text().split()[2] == "Z"


def _repo(path):
    repo = Path(path)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "pypsa-gui/backend/tools").mkdir(parents=True)
    # The real runner is invoked by absolute path but needs to use this repo as cwd.
    return repo


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
