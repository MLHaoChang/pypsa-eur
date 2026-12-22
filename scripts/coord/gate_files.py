#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
List the files changed between two commits that decide what a merge needs.

    python3 scripts/coord/gate_files.py <from> <to>

These are the workflows, the coordination scripts and the parts of the test setup that
could make a test run pass without running the tests. A PR that changes one needs a GK
OK and a SECURITY OK on its exact head (owner decision GATE-FILES-1). premerge.sh asks
for them. A deleted file counts, and a renamed one counts under both names.
"""

import subprocess
import sys
import tomllib
from pathlib import PurePosixPath

FOLDERS = (".github/", "scripts/coord/")
NAMES = (".gitattributes", "pytest.ini", "conftest.py")  # in any folder
FILES = (
    "pypsa-gui/backend/tests/_shard.py",
    "pypsa-gui/backend/tests/run_qa_drivers.py",
    "pypsa-gui/backend/tools/check_shards.py",
    "pypsa-gui/frontend/scripts/template-journeys.mjs",
)


def is_gate_file(path):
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


def gate_files(old, new):
    names = git("diff", "-z", "--name-only", "--no-renames", old, new).split("\0")
    found = [n for n in names if n and is_gate_file(n)]
    if "pixi.toml" in names and tasks(old) != tasks(new):
        found.append("pixi.toml")
    return found


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    for name in gate_files(*sys.argv[1:]):
        print(name if name.isprintable() else repr(name))


if __name__ == "__main__":
    main()
