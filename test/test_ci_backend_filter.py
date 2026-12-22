# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
The paths filter that decides whether CI runs the GUI backend suite.

#3038 changed only `gridspine/`, which the backend imports. The filter did not
list it, so the suite did not run, "GUI backend" went green, and master broke.
This test finds what the backend uses outside its own folder and fails if the
filter misses any of it. It sees imports, and paths written out in the code
(`"a/b.json"`, `ROOT / "a" / "b.json"`); a path put together at run time, or a
folder read as a whole, is invisible to it.

It lives here, not in the backend suite, because the filter decides whether that
suite runs at all.
"""

import ast
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
BACKEND = "pypsa-gui/backend/"
WORKFLOW = ROOT / ".github" / "workflows" / "test.yaml"

# Read by backend tests, but NOT in the filter: these change in most pull
# requests, and each would then start the whole backend suite. A change here can
# still break a backend test unseen until the suite runs on master. The planned
# "affected tests" job (CI-FULL-1) runs the tests that name the changed file.
LEFT_OUT = (
    "pypsa-gui/frontend/",
    "scripts/coord/",
    "docs/agents/owner-decisions.md",
)


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout
    return [f for f in out.split("\0") if f]


def _filters() -> dict[str, list[str]]:
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["changes"]["steps"]
    step = next(s for s in steps if s.get("id") == "filter")
    return yaml.safe_load(step["with"]["filters"])


def _covered(path: str, patterns: list[str]) -> bool:
    return any(
        path.startswith(p[:-2]) if p.endswith("/**") else path == p for p in patterns
    )


def _parts(node: ast.AST) -> list[str]:
    """The literal parts of `"a/b"` or `anything / "a" / "b"`."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        right = _parts(node.right)
        return _parts(node.left) + right if right else []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    return []


def outside_files(source: str, files: set[str]) -> set[str]:
    """The tracked files outside the backend whose path `source` spells out."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        path = "/".join(_parts(node)).strip("/")
        for candidate in (path, f"pypsa-gui/{path}"):
            # A bare "README.md" names a file in some output folder, not ours.
            if path == "README.md" or candidate.startswith(BACKEND):
                continue
            if candidate in files:
                found.add(candidate)
    return found


def outside_packages(source: str, top: set[str], own: set[str]) -> set[str]:
    """The repo's top-level packages `source` imports, other than the backend's own."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add(node.module.split(".")[0])
    return (names & top) - own


@pytest.fixture(scope="module")
def used() -> dict[str, str]:
    """What the backend uses outside its folder -> one backend file that uses it."""
    tracked = _tracked()
    # Names of files at the repo root are too common to be evidence, but for pixi's.
    files = {f for f in tracked if "/" in f or f in ("pixi.toml", "pixi.lock")}
    top = {f.split("/")[0] for f in tracked if f.endswith(".py") and "/" in f}
    own = {f[len(BACKEND) :].split("/")[0] for f in tracked if f.startswith(BACKEND)}
    out = {}
    for f in tracked:
        if f.startswith(BACKEND) and f.endswith(".py"):
            source = (ROOT / f).read_text()
            for path in outside_files(source, files):
                out.setdefault(path, f)
            for package in outside_packages(source, top, own):
                out.setdefault(f"{package}/any.py", f)
    return out


def test_the_filter_covers_everything_the_backend_uses(used):
    patterns = _filters()["gui_backend"]
    missed = {
        path: user
        for path, user in used.items()
        if not _covered(path, patterns) and not path.startswith(LEFT_OUT)
    }
    assert not missed, (
        "Add these to the `gui_backend` filter in .github/workflows/test.yaml, or a "
        f"change to them skips the backend suite (path: a backend file using it): {missed}"
    )


def test_the_scan_sees_imports_and_paths(used):
    assert "gridspine/any.py" in used
    assert (
        "docs/superpowers/research/2026-10-12-campus-asset-reference-costs.yaml" in used
    )
    files = {"a/b.json", "pypsa-gui/x/y.json"}
    source = 'p = ROOT / "a" / "b.json"\nq = "x/y.json"\nr = other / name\n'
    assert outside_files(source, files) == files
    assert outside_packages(
        "import gridspine.x\nfrom services.y import z\nfrom . import w\nimport json\n",
        {"gridspine", "services"},
        {"services"},
    ) == {"gridspine"}


def test_every_exception_is_still_used(used):
    unused = [p for p in LEFT_OUT if not any(path.startswith(p) for path in used)]
    assert not unused


@pytest.mark.parametrize("path", ["gridspine/handoff/emt_network.py"])
def test_the_change_that_broke_master_now_runs_the_backend(path):
    filters = _filters()
    assert _covered(path, filters["gui_backend"])
    assert _covered(path, filters["gui_journeys"])


def test_the_check_is_called_gui_backend_only_when_the_suite_ran():
    name = " ".join(
        yaml.safe_load(WORKFLOW.read_text())["jobs"]["gui-backend"]["name"].split()
    )
    out = "needs.changes.outputs.gui_backend"
    assert name == (
        f"${{{{ {out} == 'true' && 'GUI backend' "
        f"|| {out} == 'false' && 'GUI backend (not run: no backend input changed)' "
        "|| 'GUI backend (not run: changes unknown)' }}"
    )
