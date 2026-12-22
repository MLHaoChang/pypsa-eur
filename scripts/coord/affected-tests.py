#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Run the backend tests a branch affects, in parallel, and write a summary file.

From the repo root of a PR branch::

    scripts/coord/affected-tests.py [--base origin/master] [--jobs 4] [--wait]
    scripts/coord/affected-tests.py --shuffle [SEED] ...   # one process, random order
    scripts/coord/affected-tests.py --ci DIR --base HEAD^1  # select only, for CI

The files changed since the merge base with ``--base``, deleted ones included, map to
the test files under ``pypsa-gui/backend/tests`` that name them (``overlap_tests.py``
rules, or the file name written in the test) or import them, plus any changed test
file. For a gridspine file, imports are followed ``GRIDSPINE_LEVELS`` levels up: the
backend mostly reaches gridspine through its own services. Each test file runs in its own pytest process,
``--jobs`` at a time (no pytest-xdist needed). By default the run detaches into the
background and prints the summary path; ``--wait`` stays in the foreground.

The summary is ``.scratch/<branch with / as ->/affected-tests.txt``: one line per
test file, ``<file>  PASS|FAIL  <passed>p <failed>f  <s>s``, then ``DONE``. A
builder commits it with WIP, and a successor reads it after a rotation; a file
without a line was not finished. ``--shuffle`` runs every affected file once in a
single process in random order (seed printed; ``SEED`` repeats a run) to catch
state leaks, and prints ``SHUFFLE PASS|FAIL seed=<n>``.

``--ci DIR`` runs nothing. It adds ``CONTRACT_TESTS`` and writes ``DIR/files.txt``
(the test files, one per line) and ``DIR/summary.md`` (each changed file with its
number of test files), and prints ``count=<n>`` and ``jobs=[1, ..., n]`` for
``$GITHUB_OUTPUT``. "GUI backend (affected tests only)" in test.yaml runs them. This is
a quick answer for one PR; the full suite runs on the batch PR (CI-FULL-1).

Env: PREPUSH_PYTHON (backend venv python, default /root/.venv-pypsa-gui/bin/python).
"""

import argparse
import ast
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from overlap_tests import BACKEND, tests_for  # noqa: E402


GRIDSPINE_LEVELS = 3  # with 2, the test that #3038 broke is not found
# The backend part of prepush.sh's fixed contract set (contract_py).
CONTRACT_TESTS = (
    "tests/test_route_chat_disposition.py",
    "tests/test_assurance_returned_shapes.py",
    "tests/test_assurance_contracts.py",
    "tests/test_tool_error_kind_manifest.py",
)
MAX_JOBS = 4
SECONDS_PER_JOB = 1200  # test time, as shard_times.json has it: ~10 min on 2 workers
PLAIN_TEST_PATH = re.compile(r"tests/(?:\w[\w.-]*/)*test_[\w.-]*\.py")


def git(*args, root):
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, check=True
    ).stdout


def changed_files(root, base):
    """The changed paths. A deleted file counts; a renamed one counts under both names."""
    mb = git("merge-base", base, "HEAD", root=root).strip()
    out = git("diff", "-z", "--name-only", "--no-renames", mb, root=root)
    out += git("ls-files", "-z", "--others", "--exclude-standard", root=root)
    return sorted({f for f in out.split("\0") if f})


def imports(path, module):
    """The dotted names ``path`` imports, each ``from a import b`` as ``a`` and ``a.b``."""
    try:
        tree = ast.parse(path.read_text(errors="ignore"))
    except SyntaxError:  # its own tests report that
        return set()
    package = (
        module.split(".") if path.name == "__init__.py" else module.split(".")[:-1]
    )
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            up = package[: len(package) - node.level + 1] if node.level else []
            base = ".".join([*up, *filter(None, [node.module])])
            out.update([base, *(f"{base}.{a.name}" for a in node.names)])
    return out


def dotted(path):
    parts = PurePosixPath(path).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


class Importers:
    """Which backend tests reach a gridspine file, by imports."""

    def __init__(self, root):
        self.used_by = {}  # dotted name -> the modules that import it
        self.modules = {}  # module -> its file
        root = Path(root)
        for top, base in ((root / "gridspine", root), (root / BACKEND, root / BACKEND)):
            for f in top.rglob("*.py"):
                module = dotted(f.relative_to(base).as_posix())
                self.modules[module] = f
                for name in imports(f, module):
                    self.used_by.setdefault(name, set()).add(module)

    def tests(self, path):
        """The test files at most ``GRIDSPINE_LEVELS`` imports above ``path``."""
        name = PurePosixPath(path).name
        if name.endswith(".py"):
            level = {dotted(path)}
        else:  # a data file: start from the modules that name it
            level = {
                m
                for m, f in self.modules.items()
                if name in f.read_text(errors="ignore")
            }
        seen = set(level)
        for _ in range(GRIDSPINE_LEVELS):
            level = {m for name in level for m in self.used_by.get(name, ())} - seen
            seen |= level
        return {
            m.replace(".", "/") + ".py"
            for m in seen
            if m.startswith("tests.") and m.rpartition(".")[2].startswith("test_")
        }


def affected_by_file(root, files):
    """Changed file -> its backend test paths (relative to pypsa-gui/backend)."""
    backend = Path(root) / BACKEND
    texts = {
        t: t.read_text(errors="ignore") for t in backend.glob("tests/**/test_*.py")
    }
    importers = None
    out = {}
    for f in files:
        tests = set()
        runner, found = tests_for(root, f)
        if runner == "pytest":
            tests.update(found)
        p = PurePosixPath(f)
        if p.is_relative_to("gridspine"):
            importers = importers or Importers(root)
            tests.update(importers.tests(f))
        tests.update(
            t.relative_to(backend).as_posix() for t, s in texts.items() if names(s, p)
        )
        out[f] = sorted(t for t in tests if (backend / t).is_file())
    return out


def names(text, path):
    """Whether a test's text imports or names the changed file ``path``."""
    if path.suffix == ".py" and path.stem not in ("__init__", "conftest"):
        # `import a.b.c`, `from a.b.c import x`, or `from a.b import c`
        module = path.relative_to(BACKEND) if path.is_relative_to(BACKEND) else path
        full = dotted(module)
        # A helper beside the tests is also imported by its bare name.
        bare = "tests" in module.parts
        for name in {full, module.stem} if bare else {full}:
            pkg, _, stem = name.rpartition(".")
            pattern = rf"^\s*(import\s+{re.escape(name)}\b|from\s+{re.escape(name)}\s+import\b"
            if pkg:
                pattern += (
                    rf"|from\s+{re.escape(pkg)}\s+import\s+[^\n]*\b{re.escape(stem)}\b"
                )
            if re.search(pattern + ")", text, re.M):
                return True
    # Written out: "a/b.json" or "a" / "b.json". The folder's name must be there too,
    # because names such as README.md or index.ts are everywhere.
    return path.name in text and path.parent.name in text


def affected(root, files):
    """Backend test paths (relative to pypsa-gui/backend) for the changed files."""
    return sorted(
        {t for tests in affected_by_file(root, files).values() for t in tests}
    )


def select_for_ci(root, base, out):
    """Write ``--ci``'s files and return the number of jobs."""
    found = affected_by_file(root, changed_files(root, base))
    tests = sorted({*CONTRACT_TESTS, *(t for ts in found.values() for t in ts)})
    for t in tests:
        if not PLAIN_TEST_PATH.fullmatch(t) or not (Path(root) / BACKEND / t).is_file():
            raise SystemExit(
                f"cannot run the test file {t!r}: missing, or an unusual name"
            )
    times = json.loads((Path(root) / BACKEND / "tests/shard_times.json").read_text())
    typical = sorted(times.values())[len(times) // 2]
    seconds = sum(times.get(t, typical) for t in tests)
    out.mkdir(parents=True, exist_ok=True)
    (out / "files.txt").write_text("".join(f"{t}\n" for t in tests))
    untested = [f for f, ts in found.items() if not ts]
    lines = [
        "### GUI backend: affected tests only",
        "",
        f"{len(tests)} test files, {len(CONTRACT_TESTS)} of them always run. "
        "This is not the full suite: that runs on the batch PR.",
        "",
    ]
    if untested:
        lines += [
            f"**Warning: no backend test found for {len(untested)} changed files.**",
            "",
        ]
    lines += ["| Changed file | Backend test files |", "| --- | --- |"]
    for f, ts in sorted(found.items(), key=lambda item: (len(item[1]), item[0])):
        lines.append(f"| {cell(f)} | {len(ts) or 'none'} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n")
    return min(MAX_JOBS, max(1, math.ceil(seconds / SECONDS_PER_JOB)))


def cell(path):
    """A file name as inert text in a Markdown table; anyone can choose the name."""
    return re.sub(r"[^\w./ -]", lambda m: f"&#{ord(m[0])};", path)


def run_one(root, py, test):
    env = dict(os.environ, PYTHONPATH=f"{root}:{root}/{BACKEND}")
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        # counts come from junit: the repo's pytest config can hide the summary line
        xml = Path(tmp) / "r.xml"
        r = subprocess.run(
            [
                py,
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                f"--junitxml={xml}",
                test,
            ],
            cwd=Path(root) / BACKEND,
            env=env,
            capture_output=True,
            text=True,
        )
        passed = failed = 0
        try:
            suite = ET.parse(xml).getroot()
            suite = suite if suite.tag == "testsuite" else suite[0]
            n, bad, skipped = (
                int(suite.get(k, 0)) for k in ("tests", "failures", "skipped")
            )
            failed = bad + int(suite.get("errors", 0))
            passed = n - failed - skipped
        except (OSError, ET.ParseError, IndexError):
            failed = (
                0 if r.returncode == 0 else 1
            )  # no report: collection or interpreter error
    status = "PASS" if r.returncode == 0 else "FAIL"
    return f"{test}  {status}  {passed}p {failed}f  {time.time() - t0:.0f}s"


def run_batches(root, py, tests, jobs, out):
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"# affected-tests {time.strftime('%Y-%m-%d %H:%M:%S')} {len(tests)} files, {jobs} jobs\n"
    )
    t0 = time.time()
    fails = 0
    with ThreadPoolExecutor(jobs) as ex:
        futs = [ex.submit(run_one, root, py, t) for t in tests]
        for fu in as_completed(futs):
            line = fu.result()
            fails += "  FAIL  " in line
            with out.open("a") as fh:
                fh.write(line + "\n")
    with out.open("a") as fh:
        fh.write(
            f"DONE {len(tests) - fails} pass, {fails} fail, {time.time() - t0:.0f}s\n"
        )
    return fails


def run_shuffled(root, py, tests, seed):
    env = dict(
        os.environ,
        PYTHONPATH=f"{root}:{root}/{BACKEND}:{HERE}",
        PYTEST_SHUFFLE_SEED=str(seed),
    )
    print(f"shuffle seed={seed} ({len(tests)} files)", flush=True)
    r = subprocess.run(
        [
            py,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "pytest_shuffle",
            *tests,
        ],
        cwd=Path(root) / BACKEND,
        env=env,
        capture_output=True,
        text=True,
    )
    print("\n".join(r.stdout.strip().splitlines()[-8:]))
    print(
        f"SHUFFLE {'PASS' if r.returncode == 0 else 'FAIL'} seed={seed}"
        + (
            ""
            if r.returncode == 0
            else f" (repeat: scripts/coord/affected-tests.py --shuffle {seed})"
        )
    )
    return r.returncode


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="origin/master")
    ap.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 2))
    ap.add_argument("--wait", action="store_true", help="stay in the foreground")
    ap.add_argument(
        "--list", action="store_true", help="print the affected test files and stop"
    )
    ap.add_argument(
        "--ci", type=Path, metavar="DIR", help="write the selection for CI and stop"
    )
    ap.add_argument(
        "--shuffle",
        nargs="?",
        const="",
        metavar="SEED",
        help="one random-order process",
    )
    a = ap.parse_args(argv)
    root = git("rev-parse", "--show-toplevel", root=".").strip()
    if a.ci:
        jobs = select_for_ci(root, a.base, a.ci)
        print(f"count={jobs}\njobs={list(range(1, jobs + 1))}")
        return 0
    py = os.environ.get("PREPUSH_PYTHON", "/root/.venv-pypsa-gui/bin/python")
    tests = affected(root, changed_files(root, a.base))
    if a.list or not tests:
        print("\n".join(tests) if tests else "no affected backend tests")
        return 0
    if not os.access(py, os.X_OK):
        print(f"missing backend python {py} (set PREPUSH_PYTHON)", file=sys.stderr)
        return 2
    if a.shuffle is not None:
        return run_shuffled(
            root, py, tests, a.shuffle or random.SystemRandom().randrange(10**6)
        )
    branch = (
        git("rev-parse", "--abbrev-ref", "HEAD", root=root).strip().replace("/", "-")
    )
    out = Path(root) / ".scratch" / branch / "affected-tests.txt"
    if not a.wait:
        subprocess.Popen(
            [
                sys.executable,
                __file__,
                "--wait",
                "--base",
                a.base,
                "--jobs",
                str(a.jobs),
            ],
            cwd=root,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print(
            f"started {len(tests)} files in the background; summary: {out.relative_to(root)}"
        )
        return 0
    fails = run_batches(root, py, tests, a.jobs, out)
    print(out.read_text().rstrip().splitlines()[-1], f"-> {out.relative_to(root)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
