#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Run the backend tests a branch affects, in parallel, and write a summary file.

From the repo root of a PR branch::

    scripts/coord/affected-tests.py [--base origin/master] [--jobs 4] [--wait]
    scripts/coord/affected-tests.py --shuffle [SEED] ...   # one process, random order

The files changed since the merge base with ``--base`` map to the test files under
``pypsa-gui/backend/tests`` that name them (``overlap_tests.py`` rules) or import
them, plus any changed test file. Each test file runs in its own pytest process,
``--jobs`` at a time (no pytest-xdist needed). By default the run detaches into the
background and prints the summary path; ``--wait`` stays in the foreground.

The summary is ``.scratch/<branch with / as ->/affected-tests.txt``: one line per
test file, ``<file>  PASS|FAIL  <passed>p <failed>f  <s>s``, then ``DONE``. A
builder commits it with WIP, and a successor reads it after a rotation; a file
without a line was not finished. ``--shuffle`` runs every affected file once in a
single process in random order (seed printed; ``SEED`` repeats a run) to catch
state leaks, and prints ``SHUFFLE PASS|FAIL seed=<n>``.

Env: PREPUSH_PYTHON (backend venv python, default /root/.venv-pypsa-gui/bin/python).
"""

import argparse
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


def git(*args, root):
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True
    ).stdout


def changed_files(root, base):
    mb = git("merge-base", base, "HEAD", root=root).strip()
    out = git("diff", "--name-only", "--diff-filter=d", mb, root=root)
    out += git("ls-files", "--others", "--exclude-standard", root=root)
    return sorted({f for f in out.splitlines() if f})


def affected(root, files):
    """Backend test paths (relative to pypsa-gui/backend) for the changed files."""
    tests = set()
    tdir = Path(root) / BACKEND / "tests"
    texts = None
    for f in files:
        runner, found = tests_for(root, f)
        if runner == "pytest":
            tests.update(found)
        p = PurePosixPath(f)
        if (
            p.suffix == ".py"
            and p.is_relative_to(BACKEND)
            and not p.is_relative_to(BACKEND / "tests")
            and not p.stem.startswith("__")
        ):
            if texts is None:
                texts = {
                    t: t.read_text(errors="ignore") for t in tdir.glob("test_*.py")
                }
            dotted = ".".join(p.relative_to(BACKEND).with_suffix("").parts)
            pkg = dotted.rpartition(".")[0]
            # `import a.b.c`, `from a.b.c import x`, or `from a.b import c`
            pat = re.compile(
                rf"^\s*(import\s+{re.escape(dotted)}\b|from\s+{re.escape(dotted)}\s+import\b"
                + (
                    rf"|from\s+{re.escape(pkg)}\s+import\s+[^\n]*\b{re.escape(p.stem)}\b"
                    if pkg
                    else ""
                )
                + ")",
                re.M,
            )
            tests.update(
                str(PurePosixPath("tests") / t.name)
                for t, s in texts.items()
                if pat.search(s)
            )
    return sorted(t for t in tests if (Path(root) / BACKEND / t).is_file())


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
        "--shuffle",
        nargs="?",
        const="",
        metavar="SEED",
        help="one random-order process",
    )
    a = ap.parse_args(argv)
    root = git("rev-parse", "--show-toplevel", root=".").strip()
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
