"""Invariants of `build-macos.sh` that no other test can observe.

The script cannot be executed under pytest — one run provisions a venv, builds
the SPA, freezes a bundle and cuts a DMG, taking minutes and needing
`BUILD_PYTHON`. So these assert on its SOURCE. That is a weak form of test and
it is named as such here, but it is not a vacuous one: both invariants below
were violated by the shipped script, and both failures are silent at build time
and only surface as a wrong artifact or a wrong process much later.

Reading the script text is the only place either can be caught before a human
hits it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "build-macos.sh"


@pytest.fixture(scope="module")
def script_text() -> str:
    assert SCRIPT.is_file(), f"build script missing at {SCRIPT}"
    return SCRIPT.read_text(encoding="utf-8")


def test_launch_instruction_uses_an_absolute_path_not_the_app_name(script_text: str) -> None:
    """`open -a 'PyPSA Studio'` starts the WRONG bundle after a build.

    `-a` asks LaunchServices to resolve the name, and building registers the
    copy in `dist-app/`. The most recently registered bundle tends to win, so
    the documented "install then run" sequence has been measured starting
    `.../pypsa-gui/dist-app/PyPSA Studio.app/Contents/MacOS/PyPSA Studio`
    immediately after a verified install into /Applications. Nothing looks
    wrong from the UI, so the tester believes they are exercising the installed
    build while running the build directory's copy.

    CLAUDE.md documents the rule; the script's own completion banner told the
    user to break it.
    """
    offenders = [
        line.strip()
        for line in script_text.splitlines()
        if "open -a" in line and not line.lstrip().startswith("#")
    ]
    assert not offenders, (
        "build-macos.sh tells the user to launch by name; launching by name can "
        f"start the dist-app copy instead of the installed one: {offenders}"
    )


def test_launch_instruction_names_the_installed_bundle(script_text: str) -> None:
    """The banner must point at /Applications, the bundle the install line wrote."""
    assert 'open "/Applications/PyPSA Studio.app"' in script_text, (
        "build-macos.sh should tell the user to launch the INSTALLED bundle by "
        "absolute path"
    )


def test_build_runs_the_test_gate(script_text: str) -> None:
    """A packaging script that gates nothing ships whatever it is pointed at.

    The secret scan is the only gate the script had, and it only inspects the
    bundle's contents. Nothing checked that the source it froze passes its own
    suite, so a red commit packages and installs exactly as quietly as a green
    one.
    """
    assert "gui-tests" in script_text, (
        "build-macos.sh runs no test gate — `pixi run gui-tests` is the "
        "project's canonical suite and belongs in the build"
    )


def test_gate_runs_after_the_spa_build_and_before_the_freeze(script_text: str) -> None:
    """Ordering is the whole point, and it is not arbitrary.

    `test_local_mode_e2e.py` covers the backend serving the built SPA — the
    exact seam a desktop build depends on. Those tests SKIP when
    `frontend/dist/` is absent, so a gate placed before the SPA build reports
    green while silently skipping the only tests that exercise packaging. That
    happened: four tests skipped in the gating run and passed only when re-run
    by hand after the build.

    Gating before the freeze then means a red suite costs seconds, not a full
    PyInstaller run.
    """
    spa = script_text.index("npm run build")
    gate = script_text.index("gui-tests")
    # Anchor on the step banner, not the pyinstaller invocation: the real line
    # reads `"$VENV/bin/pyinstaller" pypsa-gui.spec`, so the obvious substring
    # `pyinstaller pypsa-gui.spec` never matches and .index would raise here
    # rather than assert — a test that dies is not a test that passes.
    freeze = script_text.index('step "Freezing the app"')

    assert spa < gate, (
        "the gate runs before the SPA is built, so the local-mode e2e tests "
        "skip and the suite reads green without covering the packaged seam"
    )
    assert gate < freeze, "the gate runs after the freeze, wasting a build on a red suite"


# ── the split gate, run for real against stubbed tools ─────────────────────
#
# The script itself runs here, in a throwaway repository, with stand-ins for
# npm, pixi, pip and PyInstaller. The stand-in for PyInstaller leaves a file
# behind, so "was an app frozen?" is observed, not read off the source.


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


class _Checkout:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.gui = root / "pypsa-gui"
        self.results = self.gui / "backend" / "test-results"
        tools = self.gui / "backend" / "tools"
        tools.mkdir(parents=True)
        shutil.copy(SCRIPT, self.gui)
        shutil.copy(SCRIPT.parent / "backend" / "tools" / "check_shards.py", tools)
        for name in ("a", "b"):
            path = self.gui / "backend" / "tests" / f"test_{name}.py"
            path.parent.mkdir(exist_ok=True)
            path.write_text("def test_x():\n    pass\n")
        for name in ("project_templates/_build.py", "smoke/check_bundle.py"):
            path = self.gui / "backend" / name
            path.parent.mkdir()
            path.write_text("")
        spa = self.gui / "frontend" / "dist" / "spa.html"
        spa.parent.mkdir(parents=True)
        spa.write_text("")
        (root / ".gitignore").write_text(
            "/bin\n/pypsa-gui/.build-venv\n/pypsa-gui/backend/test-results\n__pycache__\n"
        )
        venv = self.gui / ".build-venv" / "bin"
        _executable(venv / "python", f'exec "{sys.executable}" "$@"\n')
        _executable(venv / "pip", "")
        _executable(venv / "pyinstaller", f'touch "{root}/bin/frozen"\n')
        _executable(root / "bin" / "npm", "")
        _executable(root / "bin" / "pixi", f'echo "$@" > "{root}/bin/pixi-args"\nexit ${{GATE_RC:-0}}\n')
        self.git("init", "-q")
        self.commit()

    def git(self, *args: str) -> str:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        return subprocess.run(
            ["git", *who, *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")

    def build(self, **env: str) -> subprocess.CompletedProcess:
        path = f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}"
        clean = {k: v for k, v in os.environ.items() if k not in ("GATE_SHARD", "GATE_REPORTS")}
        return subprocess.run(
            ["bash", str(self.gui / "build-macos.sh")],
            env=clean | {"PATH": path, "SKIP_DMG": "1"} | env,
            capture_output=True,
            text=True,
            timeout=120,
        )

    @property
    def frozen(self) -> bool:
        return (self.root / "bin" / "frozen").exists()

    @property
    def pixi_args(self) -> str:
        return (self.root / "bin" / "pixi-args").read_text().strip()

    def reports(self) -> Path:
        """What two green parts of the gate upload."""
        out = self.root / "bin" / "reports"
        for k, name in enumerate("ab"):
            part = out / f"part-{k}"
            part.mkdir(parents=True)
            record = {
                "shard": k,
                "num_shards": 2,
                "collected": {"tests/test_a.py": 1, "tests/test_b.py": 1},
                "selected": {f"tests/test_{name}.py": 1},
            }
            (part / "shard-record.json").write_text(json.dumps(record))
            (part / "junit.xml").write_text(_junit())
            (part / "commit.txt").write_text(self.git("rev-parse", "HEAD") + "\n")
        return out


def _junit(tests: int = 1, failures: int = 0, errors: int = 0) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?><testsuites name="pytest tests">'
        f'<testsuite name="pytest" errors="{errors}" failures="{failures}" '
        f'skipped="0" tests="{tests}" time="1.0">'
    )


@pytest.fixture
def checkout(tmp_path: Path) -> _Checkout:
    return _Checkout(tmp_path)


def test_a_plain_build_runs_the_whole_suite_here(checkout: _Checkout) -> None:
    done = checkout.build()
    assert done.returncode == 0, done.stdout + done.stderr
    assert checkout.pixi_args == "run gui-tests -n auto --dist loadfile"
    assert checkout.frozen


def test_a_red_gate_freezes_nothing(checkout: _Checkout) -> None:
    assert checkout.build(GATE_RC="1").returncode != 0
    assert not checkout.frozen


def test_one_part_of_the_gate_runs_its_share_and_builds_no_app(checkout: _Checkout) -> None:
    done = checkout.build(GATE_SHARD="2/5")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "--num-shards=5 --shard-id=1 " in checkout.pixi_args
    assert (checkout.results / "commit.txt").read_text().strip() == checkout.git(
        "rev-parse", "HEAD"
    )
    assert not checkout.frozen


def test_a_red_part_fails_and_leaves_no_commit_stamp(checkout: _Checkout) -> None:
    assert checkout.build(GATE_SHARD="1/5", GATE_RC="1").returncode != 0
    assert not (checkout.results / "commit.txt").exists()


def test_green_reports_for_this_commit_let_the_build_freeze(checkout: _Checkout) -> None:
    done = checkout.build(GATE_REPORTS=str(checkout.reports()))
    assert done.returncode == 0, done.stdout + done.stderr
    assert checkout.frozen
    assert not (checkout.root / "bin" / "pixi-args").exists()


@pytest.mark.parametrize(
    "name, content",
    [
        pytest.param("junit.xml", _junit(failures=1), id="a-failure"),
        pytest.param("junit.xml", _junit(errors=1), id="an-error"),
        pytest.param("junit.xml", _junit(tests=0), id="a-test-that-never-ran"),
        pytest.param("junit.xml", "", id="an-empty-report"),
        pytest.param("junit.xml", None, id="no-report"),
        pytest.param("commit.txt", "0" * 40, id="another-commit"),
        pytest.param("commit.txt", None, id="no-commit"),
        pytest.param("shard-record.json", None, id="a-missing-part"),
    ],
)
def test_reports_that_prove_less_than_a_full_green_gate_freeze_nothing(
    checkout: _Checkout, name: str, content: str | None
) -> None:
    path = checkout.reports() / "part-1" / name
    if content is None:
        path.unlink()
    else:
        path.write_text(content)
    done = checkout.build(GATE_REPORTS=str(checkout.root / "bin" / "reports"))
    assert done.returncode != 0
    assert "::error::" in done.stdout
    assert not checkout.frozen


def test_an_empty_reports_folder_freezes_nothing(checkout: _Checkout) -> None:
    empty = checkout.root / "bin" / "none"
    empty.mkdir()
    assert checkout.build(GATE_REPORTS=str(empty)).returncode != 0
    assert not checkout.frozen


@pytest.mark.parametrize("env", [{"GATE_SHARD": "1/5"}, {"GATE_REPORTS": "reports"}])
def test_a_split_gate_refuses_uncommitted_changes(checkout: _Checkout, env: dict) -> None:
    if "GATE_REPORTS" in env:
        env = {"GATE_REPORTS": str(checkout.reports())}
    (checkout.gui / "backend" / "tests" / "test_a.py").write_text("")
    done = checkout.build(**env)
    assert done.returncode == 2
    assert "uncommitted changes" in done.stderr
    assert not checkout.frozen


@pytest.mark.parametrize(
    "env",
    [
        {"GATE_SHARD": "0/5"},
        {"GATE_SHARD": "5"},
        {"GATE_SHARD": "x"},
        {"GATE_SHARD": "1/5", "GATE_REPORTS": "somewhere"},
    ],
)
def test_a_malformed_gate_setting_is_refused(checkout: _Checkout, env: dict) -> None:
    assert checkout.build(**env).returncode == 2
    assert not checkout.frozen


def test_the_macos_workflow_builds_only_after_every_part_of_the_gate() -> None:
    text = (SCRIPT.parents[1] / ".github" / "workflows" / "desktop-macos.yaml").read_text()
    gate, build = text.split("\n  test-gate:\n", 1)[1].split("\n  build-and-smoke:\n", 1)
    assert "shard: [1, 2, 3, 4, 5]" in gate
    assert "GATE_SHARD: ${{ matrix.shard }}/5" in gate
    assert "continue-on-error" not in text
    head = build.split("    steps:\n", 1)[0]
    assert "\n    needs: test-gate\n" in head
    assert "\n    if:" not in head
    assert "GATE_REPORTS: ${{ runner.temp }}/gate" in build
