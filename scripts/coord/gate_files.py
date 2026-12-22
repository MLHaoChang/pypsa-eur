#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Say which reviews the files changed between two commits need.

    python3 scripts/coord/gate_files.py <from> <to>

Prints "<reviewer><TAB><a file that asks for it>", and "GATE<TAB><file>" for the first
gate file. premerge.sh asks for these reviews and gates.py shows them.

Non-test code needs GK and a SECOND PASS, and a screen UX as well. A test file or
pixi.lock needs GK, also when nothing else changes (owner decision TEST-REVIEW-1); the
notes under docs/, doc/ and .scratch/ need no review. Gate files are the
workflows, the coordination scripts, the agent settings and hooks, the template copies
of all these, and the parts of the test setup that could make a test run pass without
running the tests. A PR that changes one needs a GK OK and a SECURITY OK on its exact
head (owner decision GATE-FILES-1). A deleted file counts, and a renamed one counts
under both names.
"""

import json
import re
import subprocess
import sys
import tomllib
from pathlib import PurePosixPath

TEMPLATE = "templates/agent-coordination/files/"  # its dot-github/ is a .github/
PREFIXES = (
    ".github/",
    ".claude/hooks/",
    "scripts/coord/",
    "pypsa-gui/frontend/scripts/template-journeys",
)
TESTS = "pypsa-gui/backend/tests"
FILES = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".mcp.json",
    f"{TESTS}/run_qa_drivers.py",
    # What the conftest.py files load, before any test runs.
    f"{TESTS}/__init__.py",
    f"{TESTS}/_shard.py",
    f"{TESTS}/_source_watch.py",
    f"{TESTS}/assurance_acceptance/__init__.py",
    f"{TESTS}/assurance_acceptance/support.py",
    "pypsa-gui/backend/tools/check_shards.py",
)
# In any folder: what decides which tests run.
NAME = re.compile(
    r"\.gitattributes|\.?pytest\.(ini|toml)|tox\.ini|setup\.cfg|conftest\.py"
    r"|(vite|vitest)\.(config|setup|workspace)\.\w+"
)
CODE = re.compile(r"(gridspine|pypsa-gui|scripts)/")
SCREEN = re.compile(r"pypsa-gui/frontend/src/")
TEST = re.compile(
    r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.py$|conftest\.py$|\.test\.tsx?$"
)

NOTES = re.compile(r"(docs?|\.scratch)/")
LOCK = "pixi.lock"


def is_code(path):
    return bool(CODE.match(path)) and not TEST.search(path)


def is_test(path):
    """A test file, or the lock file that decides which versions the tests run with."""
    return path == LOCK or (bool(TEST.search(path)) and not NOTES.match(path))


def is_gate_file(path):
    if path.startswith(TEMPLATE):
        path = re.sub(r"^dot-", ".", path.removeprefix(TEMPLATE))
    name = PurePosixPath(path).name
    return path.startswith(PREFIXES) or path in FILES or bool(NAME.fullmatch(name))


def is_partly_gate(path):
    """Whether only some tables of the file count: the ones ``gate_part`` reads."""
    return path == "pixi.toml" or PurePosixPath(path).name == "pyproject.toml"


def required(files, gate=None):
    """
    ``{reviewer: a file that asks for it}`` for the changed ``files``.

    ``gate`` is the first gate file, for a caller that has compared the contents.
    """
    gate = gate or next(filter(is_gate_file, files), None)
    code = next(filter(is_code, files), None)
    test = next(filter(is_test, files), None)
    screen = next((f for f in files if is_code(f) and SCREEN.match(f)), None)
    need = {
        "GK": gate or code or test,
        "SECOND PASS": code,
        "SECURITY": gate,
        "UX": screen,
    }
    return {who: file for who, file in need.items() if file}


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def gate_part(commit, path):
    """What counts of ``path`` at ``commit``: its git entry, or the tables CI tests use."""
    entry = git("ls-tree", "--full-tree", commit, "--", path)
    if not entry or not is_partly_gate(path):
        return entry
    try:
        config = tomllib.loads(git("show", f"{commit}:{path}"))
    except tomllib.TOMLDecodeError:
        return entry
    if path != "pixi.toml":
        return json.dumps(config.get("tool", {}).get("pytest"), default=str)
    # Tasks are the commands CI runs; activation sets the environment they run in.
    parts = [config, *config.get("feature", {}).values()]
    parts += [t for part in parts for t in part.get("target", {}).values()]
    keep = [{k: p[k] for k in ("tasks", "activation") if p.get(k)} for p in parts]
    return json.dumps([k for k in keep if k], default=str)


def changed_files(old, new):
    names = git("diff", "-z", "--name-only", "--no-renames", old, new).split("\0")
    return [n for n in names if n]


def gate_files(old, new):
    return [
        n
        for n in changed_files(old, new)
        if is_gate_file(n)
        or (is_partly_gate(n) and gate_part(old, n) != gate_part(new, n))
    ]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    old, new = sys.argv[1:]
    gate = next(iter(gate_files(old, new)), None)
    rows = {
        **({"GATE": gate} if gate else {}),
        **required(changed_files(old, new), gate),
    }
    for who, name in rows.items():
        print(f"{who}\t{name if name.isprintable() else repr(name)}")


if __name__ == "__main__":
    main()
