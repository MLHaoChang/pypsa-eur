# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
The paths filter that decides whether CI runs the GUI backend suite.

#3038 changed only `gridspine/`, which the backend imports. The filter did not
list it, so the suite did not run, "GUI backend" went green, and master broke.
This test finds what the backend uses outside its own folder and fails if the
filter misses any of it. It sees imports, and files and folders written out in the
code (`"a/b.json"`, `ROOT / "a" / "b.json"`, `ROOT / "a" / "b"`), and files named in
the JSON the tests and smoke checks read. It cannot see:

- a path put together at run time, such as `ROOT / folder / name`;
- a folder written as one name (`ROOT / "data"`), a word too common to be evidence;
- a file at the repo root other than pixi's, and any README.md at the root;
- a path named in other data files, such as the source of a library pack;
- what a file outside the backend reads or imports in turn;
- what a command started by the backend reads.

It lives here, not in the backend suite, because the filter decides whether that
suite runs at all.
"""

import ast
import json
import subprocess
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path, PurePosixPath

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
    "templates/agent-coordination/files/scripts/coord/",
    "docs/agents/owner-decisions.md",
)

# Folders the backend names but does not read as a whole -> what it takes from them.
# The files are in the filter or in LEFT_OUT.
READ_IN_PART = {
    ".scratch/library-gap-implementation/": "register/ and native-inventory.json",
    "docs/agents/": "owner-decisions.md",
}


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


@lru_cache(maxsize=1)
def _nodes(source: str) -> list[ast.AST]:
    return list(ast.walk(ast.parse(source)))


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
    for node in _nodes(source):
        path = "/".join(_parts(node)).strip("/")
        for candidate in (path, f"pypsa-gui/{path}"):
            # A bare "README.md" names a file in some output folder, not ours.
            if path == "README.md" or candidate.startswith(BACKEND):
                continue
            if candidate in files:
                found.add(candidate)
    return found


def _strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        yield from _strings([*value, *value.values()])
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def outside_folders(source: str, folders: set[str]) -> set[str]:
    """
    The folders outside the backend that `source` spells out in two or more parts.

    A folder that only leads to a longer written-out path is not reported.
    """
    nodes = _nodes(source)
    leads_on = {
        id(n.left)
        for n in nodes
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and _parts(n)
    }
    found = set()
    for node in nodes:
        path = "/".join(_parts(node)).strip("/")
        if "/" in path and id(node) not in leads_on:
            found.update(
                c
                for c in (path, f"pypsa-gui/{path}")
                if c in folders and not f"{c}/".startswith(BACKEND)
            )
    return found


def outside_packages(source: str, top: set[str], own: set[str]) -> set[str]:
    """The repo's top-level packages `source` imports, other than the backend's own."""
    names = set()
    for node in _nodes(source):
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
    folders = {str(p) for f in tracked for p in PurePosixPath(f).parents}
    top = {f.split("/")[0] for f in tracked if f.endswith(".py") and "/" in f}
    own = {f[len(BACKEND) :].split("/")[0] for f in tracked if f.startswith(BACKEND)}
    out = {}
    for f in tracked:
        if f.startswith((f"{BACKEND}tests/", f"{BACKEND}smoke/")) and f.endswith(
            ".json"
        ):
            for path in files.intersection(
                _strings(json.loads((ROOT / f).read_text()))
            ):
                if not path.startswith(BACKEND):
                    out.setdefault(path, f)
        if f.startswith(BACKEND) and f.endswith(".py"):
            source = (ROOT / f).read_text()
            for path in outside_files(source, files):
                out.setdefault(path, f)
            for folder in outside_folders(source, folders):
                out.setdefault(f"{folder}/", f)
            for package in outside_packages(source, top, own):
                out.setdefault(f"{package}/any.py", f)
    return out


def test_the_filter_covers_everything_the_backend_uses(used):
    patterns = _filters()["gui_backend"]
    missed = {
        path: user
        for path, user in used.items()
        if not _covered(path, patterns)
        and not path.startswith(LEFT_OUT)
        and path not in READ_IN_PART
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
    assert ".scratch/guided-results/issues/05-expert-results-parity.md" in used
    files = {"a/b.json", "pypsa-gui/x/y.json"}
    source = 'p = ROOT / "a" / "b.json"\nq = "x/y.json"\nr = other / name\n'
    assert outside_files(source, files) == files
    assert outside_packages(
        "import gridspine.x\nfrom services.y import z\nfrom . import w\nimport json\n",
        {"gridspine", "services"},
        {"services"},
    ) == {"gridspine"}


def test_the_scan_sees_folders():
    folders = {"a/b", "a/b/c", "pypsa-gui/x/y", "data"}
    assert outside_folders('p = ROOT / "a" / "b"', folders) == {"a/b"}
    assert outside_folders('p = ROOT / "a/b" / name', folders) == {"a/b"}
    assert outside_folders('p = GUI / "x" / "y"', folders) == {"pypsa-gui/x/y"}
    assert outside_folders('p = ROOT / "a" / "b" / "c"', folders) == {"a/b/c"}
    assert outside_folders('p = ROOT / "data"', folders) == set()


def test_every_exception_is_still_used(used):
    unused = [
        p
        for p in (*LEFT_OUT, *READ_IN_PART)
        if not any(path.startswith(p) for path in used)
    ]
    assert not unused


def test_the_change_that_broke_master_now_runs_the_backend():
    filters = _filters()
    path = "gridspine/handoff/emt_network.py"
    assert _covered(path, filters["gui_backend"])
    assert _covered(path, filters["gui_journeys"])


@pytest.mark.parametrize(
    "entry, reported",
    [("gridspine/**", "gridspine/any.py"), ("tests/gridspine/**", "tests/gridspine/")],
)
def test_the_scan_reports_a_dropped_entry(used, entry, reported):
    patterns = [p for p in _filters()["gui_backend"] if p != entry]
    assert reported in used and not _covered(reported, patterns)


def test_the_check_is_called_gui_backend_only_when_the_suite_ran():
    name = " ".join(
        yaml.safe_load(WORKFLOW.read_text())["jobs"]["gui-backend"]["name"].split()
    )
    out = "needs.changes.outputs.gui_backend"
    assert name == (
        f"${{{{ {out} == 'true' && 'GUI backend' "
        f"|| {out} == 'false' && 'GUI backend (not run: no file in its filter changed)' "
        "|| 'GUI backend (not run: changes unknown)' }}"
    )
