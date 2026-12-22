# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Name the check runs a head must have before "all success" can be believed.

``premerge.sh`` and ``ciwait.sh`` pipe the head's check runs in as tab-separated
``status conclusion name`` lines and read the missing names, one per line. The
main Test workflow creates its check runs in stages, so a head can show only the
quick checks, all green, for a while (coord-tooling issue 01, #1947 and #1949).

Nothing is required until the head has any check run. Then the "Changes" job
must exist; once it has completed, "GUI backend" and "GUI frontend" must exist
too (a job skipped for lack of changes still has a check run, and the Changes
job's outputs are not in the check-runs API, so both are always required).

"GUI backend" is that check's name only when the backend suite ran. When no
backend input changed, the check says so in its name (``NOT_NEEDED``), and that
is accepted in its place. A skipped "GUI backend" ran nothing, so it counts as
missing.

    python3 scripts/coord/ci_required.py < runs.tsv
"""

import sys

CHANGES = "Changes"
AFTER_CHANGES = ("GUI backend", "GUI frontend")
NOT_NEEDED = "GUI backend (not run: no backend input changed)"  # test.yaml's name


def missing(runs):
    """``runs``: iterable of (status, conclusion, name). Return the missing names."""
    runs = [tuple(r) for r in runs]
    if not runs:
        return []
    by_name = {r[2]: r for r in runs}
    if CHANGES not in by_name:
        return [CHANGES]
    if by_name[CHANGES][0] != "completed":
        return list(AFTER_CHANGES)
    present = set(by_name)
    if by_name.get("GUI backend", ("", "", ""))[1] == "skipped":
        present.discard("GUI backend")
    if NOT_NEEDED in present:
        present.add("GUI backend")
    return [n for n in AFTER_CHANGES if n not in present]


def main():
    rows = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
    for name in missing(r for r in rows if len(r) >= 3):
        print(name)


if __name__ == "__main__":
    main()
