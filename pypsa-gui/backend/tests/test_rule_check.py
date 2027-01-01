"""Regression tests for the opt-in rule mutation runner."""

from __future__ import annotations

import importlib.util
import json
import os
import runpy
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
    mutate = runpy.run_path(str(REPO / "scripts/coord/mutants.py"))["mutants"]
    candidates = rule_check.python_changes(src, {2, 3}, mutate)
    plan = rule_check.FilePlan(
        "example.py",
        Path("example.py"),
        "pytest",
        ["test_example.py"],
        candidates,
        src.encode(),
    )
    changes = [trial.change for trial in rule_check._fair([plan])]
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
                    "numTotalTests": 1,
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
                    ],
                }
            )
        )
        return "FAIL", "vitest failed", ""

    monkeypatch.setattr(rule_check, "_run_group", run)
    work = rule_check.TemporaryWorktree(Path("/repo"), "HEAD", tmp_path)
    try:
        status, output, failed_case = rule_check._run_tests(
            work, "vitest", ["src/rule.test.ts"], 5
        )
        assert status == "FAIL"
        assert failed_case == "rule sites > flips a guard"
        command = captured["command"]
        assert command[command.index("--bail") + 1] == "1"
        assert "--no-cache" in command
        assert command[-1] == "src/rule.test.ts"
    finally:
        work.cleanup()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _rule_repo(tmp_path: Path, *, marker: Path | None = None) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    tests = repo / "pypsa-gui/backend/tests"
    source = repo / "pypsa-gui/backend/services/x.py"
    tests.mkdir(parents=True)
    source.parent.mkdir(parents=True)
    helpers = repo / "scripts/coord"
    helpers.mkdir(parents=True)
    for helper in ("mutants.py", "overlap_tests.py"):
        (helpers / helper).write_bytes((REPO / "scripts/coord" / helper).read_bytes())
    source.write_text("def allowed(x):\n    return x > 0\n")
    marker_expression = ""
    if marker is not None:
        marker_expression = (
            "\nimport os, time\n"
            "if not allowed(0) and os.environ.get('RULE_CHECK_MARKER'):\n"
            "    p = Path(os.environ['RULE_CHECK_MARKER'])\n"
            "    ready = p.with_suffix('.ready')\n"
            "    ready.write_text(str(Path(allowed.__code__.co_filename).resolve()))\n"
            "    ready.replace(p)\n"
            "    time.sleep(60)\n"
        )
    (tests / "test_x.py").write_text(
        "from pathlib import Path\nfrom services.x import allowed\n"
        + marker_expression
        + "\ndef test_inclusive_boundary():\n    assert allowed(0)\n"
    )
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "rule-check@example.invalid")
    _git(repo, "config", "user.name", "Rule Check Test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    source.write_text("def allowed(x):\n    return x >= 0\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "inclusive boundary")
    return repo, source


def _command(repo: Path, source: Path) -> list[str]:
    return [
        sys.executable,
        str(RUNNER),
        "--base",
        "HEAD~1",
        "--minutes",
        "5",
        str(source.relative_to(repo)),
    ]


def _dirty_parent(source: Path) -> bytes:
    dirty = b"def allowed(x):\n    return x >= 100\n"
    source.write_bytes(dirty)
    return dirty


def _owned_temp_dir(source_path: Path) -> Path:
    for parent in source_path.parents:
        if (parent / ".rule-check-owned.json").is_file():
            return parent
    raise AssertionError(f"runner did not create an owned temp copy for {source_path}")


def _wait_for_marker(proc: subprocess.Popen[str], marker: Path) -> str:
    deadline = time.monotonic() + 150
    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    if not marker.exists() and proc.poll() is None:
        proc.terminate()
    assert marker.exists(), proc.communicate(timeout=20)
    return marker.read_text()


@pytest.fixture(autouse=True)
def _disable_unneeded_plugins_in_child_fixture(monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")


def test_dirty_parent_runs_committed_head_copy_and_reports_each_detected_rule(tmp_path):
    repo, source = _rule_repo(tmp_path)
    dirty = _dirty_parent(source)
    result = subprocess.run(
        _command(repo, source), cwd=repo, capture_output=True, text=True, timeout=180
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "NOTICED" in result.stdout
    assert "time=" in result.stdout
    assert "test_x.py::test_inclusive_boundary" in result.stdout
    assert source.read_bytes() == dirty
    assert not (repo / "pypsa-gui/backend/tests/.rule-check-marker").exists()


@pytest.mark.parametrize("stop_signal", [signal.SIGHUP, signal.SIGINT])
def test_hup_and_int_clean_temp_copy_without_touching_dirty_parent_or_other_process(
    tmp_path, stop_signal
):
    repo, source = _rule_repo(tmp_path, marker=tmp_path / "active-copy")
    dirty = _dirty_parent(source)
    marker = tmp_path / "active-copy"
    env = os.environ.copy()
    env["RULE_CHECK_MARKER"] = str(marker)
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(240)"])
    try:
        proc = subprocess.Popen(
            _command(repo, source),
            cwd=repo,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        copied_source = Path(_wait_for_marker(proc, marker))
        assert copied_source != source.resolve()
        assert copied_source.read_text() == "def allowed(x):\n    return (x > 0)\n"
        assert source.read_bytes() == dirty
        temp_dir = _owned_temp_dir(copied_source)
        proc.send_signal(stop_signal)
        stdout, stderr = proc.communicate(timeout=15)
        assert proc.returncode != 0, (stdout, stderr)
        assert not temp_dir.exists(), (stdout, stderr)
        assert source.read_bytes() == dirty
        assert unrelated.poll() is None
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=5)


def test_sigkill_leaves_only_named_temp_copy_and_next_run_reports_it(tmp_path):
    repo, source = _rule_repo(tmp_path, marker=tmp_path / "active-copy")
    dirty = _dirty_parent(source)
    marker = tmp_path / "active-copy"
    env = os.environ.copy()
    env["RULE_CHECK_MARKER"] = str(marker)
    proc = subprocess.Popen(
        _command(repo, source),
        cwd=repo,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    copied_source = Path(_wait_for_marker(proc, marker))
    temp_dir = _owned_temp_dir(copied_source)
    proc.kill()
    proc.wait(timeout=5)
    assert temp_dir.exists()
    assert source.read_bytes() == dirty

    env.pop("RULE_CHECK_MARKER")
    result = subprocess.run(
        _command(repo, source),
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert str(temp_dir) in result.stdout
    assert temp_dir.exists()
    assert source.read_bytes() == dirty


def test_changed_lines_are_from_merge_base_to_head_not_worktree(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "src.py"
    source.write_text("a = 1\nb = 1\nc = 1\n")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "rule-check@example.invalid")
    _git(repo, "config", "user.name", "Rule Check Test")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-qm", "base")
    source.write_text("a = 1\nb = 2\nc = 1\n")
    _git(repo, "add", "src.py")
    _git(repo, "commit", "-qm", "change")
    source.write_text("a = 1\nb = 2\nc = 3\n")
    assert rule_check.changed_lines_for(repo, "src.py", "HEAD~1") == {2}


def test_help_does_not_import_the_developers_mutation_helper(tmp_path):
    runner = tmp_path / "pypsa-gui/backend/tools/rule_check.py"
    runner.parent.mkdir(parents=True)
    runner.write_bytes(RUNNER.read_bytes())
    helper = tmp_path / "scripts/coord/mutants.py"
    helper.parent.mkdir(parents=True)
    (helper.parents[1] / "__init__.py").touch()
    helper.write_text('raise RuntimeError("developer helper was imported")\n')

    result = subprocess.run(
        [sys.executable, str(runner), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
    assert "--minutes" in result.stdout
    assert not (helper.parent / "__pycache__").exists()


def test_pytest_report_rows_count_as_a_passing_baseline(tmp_path, monkeypatch):
    monkeypatch.setattr(
        rule_check,
        "_run_group",
        lambda *_a: ("PASS", "summary\nPASSED test_example.py::test_rule\n", ""),
    )
    work = rule_check.TemporaryWorktree(Path("/repo"), "HEAD", tmp_path)
    try:
        assert (
            rule_check._run_tests(work, "pytest", ["test_example.py"], 5)[0] == "PASS"
        )
    finally:
        work.cleanup()


def test_expired_trial_does_not_launch_a_baseline(tmp_path, monkeypatch):
    def unexpected_baseline(*_args):
        pytest.fail("The checker started a baseline after its deadline")

    monkeypatch.setattr(rule_check, "_run_tests", unexpected_baseline)
    plan = rule_check.FilePlan(
        "example.py", tmp_path / "example.py", "pytest", ["test_example.py"], [], b""
    )
    trial = rule_check.Trial(
        plan, rule_check.Change(1, "before", "after", "after", "guard")
    )
    assert rule_check._trial_result(None, trial, time.monotonic() - 1) == (
        "NOT RUN",
        "global time budget exhausted",
        0.0,
    )
