#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
List the files changed between two commits that decide what a merge needs.

    python3 scripts/coord/gate_files.py <from> <to>
    python3 scripts/coord/gate_files.py --code <from> <to>  # changed non-test code

Gate files are the workflows, the coordination scripts, the agent settings and hooks,
the template copies of all these, and the parts of the test setup that could make a test
run pass without running the tests. A PR that changes one needs a GK
OK and a SECURITY OK on its exact head (owner decision GATE-FILES-1). A PR that changes
non-test code needs a second pass. premerge.sh asks for all of them, and gates.py shows
them. A deleted file counts, and a renamed one counts under both names.
"""

import re
import subprocess
import sys
import tomllib
from pathlib import PurePosixPath

TEMPLATE = "templates/agent-coordination/files/"  # its dot-github/ is a .github/
FOLDERS = (".github/", ".claude/hooks/", "scripts/coord/")
NAMES = (".gitattributes", "pytest.ini", "conftest.py")  # in any folder
FILES = (
    ".claude/settings.json",
    "pypsa-gui/backend/tests/_shard.py",
    "pypsa-gui/backend/tests/run_qa_drivers.py",
    "pypsa-gui/backend/tools/check_shards.py",
    "pypsa-gui/frontend/scripts/template-journeys.mjs",
)

CODE = re.compile(r"(gridspine|pypsa-gui|scripts)/")
TEST = re.compile(
    r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.py$|conftest\.py$|\.test\.tsx?$"
)


def is_code(path):
    return bool(CODE.match(path)) and not TEST.search(path)


def is_gate_file(path):
    if path.startswith(TEMPLATE):
        path = re.sub(r"^dot-", ".", path.removeprefix(TEMPLATE))
    return (
        path.startswith(FOLDERS) or PurePosixPath(path).name in NAMES or path in FILES
    )


def git(*args):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout


def tasks(commit):
    """Every pixi task at ``commit``; the test commands CI runs are among them."""
    if not git("ls-tree", commit, "--", "pixi.toml"):
        return None
    config = tomllib.loads(git("show", f"{commit}:pixi.toml"))
    parts = [config, *config.get("feature", {}).values()]
    parts += [t for part in parts for t in part.get("target", {}).values()]
    return [part.get("tasks") for part in parts if part.get("tasks")]


def changed_files(old, new):
    names = git("diff", "-z", "--name-only", "--no-renames", old, new).split("\0")
    return [n for n in names if n]


def gate_files(old, new):
    names = changed_files(old, new)
    found = [n for n in names if is_gate_file(n)]
    if "pixi.toml" in names and tasks(old) != tasks(new):
        found.append("pixi.toml")
    return found


def main():
    args = sys.argv[1:]
    code = args[:1] == ["--code"]
    if len(args) != 2 + code:
        sys.exit(__doc__)
    found = filter(is_code, changed_files(*args[1:])) if code else gate_files(*args)
    for name in found:
        print(name if name.isprintable() else repr(name))


if __name__ == "__main__":
    main()
