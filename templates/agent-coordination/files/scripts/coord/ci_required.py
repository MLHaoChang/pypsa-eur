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

    python3 scripts/coord/ci_required.py < runs.tsv

The label ``lands-in-batch`` makes the Test workflow skip itself, and putting it on
ends a run in progress. ``--label-skip`` reads that (the last column is the id):
``drop <id>`` names a cancelled run that says nothing, ``untested`` says this head
was not tested. A skipped run never stands in for one that ran, and a failure is
never dropped.

    python3 scripts/coord/ci_required.py --label-skip < runs.tsv
"""

import sys

CHANGES = "Changes"
AFTER_CHANGES = ("GUI backend", "GUI frontend")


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
    # A run that skipped itself has these check runs too, all skipped: beside a
    # run that did not, it must not stand in for that run's own.
    changes = [r for r in runs if r[2] == CHANGES]
    skipped = sum(r[1] == "skipped" for r in changes)
    if skipped == len(changes):
        skipped = 0
    return [n for n in AFTER_CHANGES if sum(r[2] == n for r in runs) <= skipped]


def label_skip(runs):
    """``runs``: (status, conclusion, name, id). Return (ids to drop, untested)."""
    runs = [(r[0], r[1], r[2], int(r[3])) for r in runs]
    passed = {}
    for _, conclusion, name, run_id in runs:
        if conclusion == "success":
            passed[name] = max(run_id, passed.get(name, 0))
    cancelled = [r for r in runs if r[1] == "cancelled"]
    # Cancelled, then run again and passed: the later run counts.
    drop = {r[3] for r in cancelled if passed.get(r[2], 0) > r[3]}
    changes = [r[1] for r in runs if r[2] == CHANGES]
    if "skipped" not in changes:
        return drop, False
    cut = {r[3] for r in cancelled} - drop
    return drop | cut, bool(cut) or all(c == "skipped" for c in changes)


def main():
    rows = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
    if sys.argv[1:] == ["--label-skip"]:
        drop, untested = label_skip((*r[:3], r[-1]) for r in rows if len(r) >= 4)
        for run_id in sorted(drop):
            print(f"drop {run_id}")
        if untested:
            print("untested")
        return
    for name in missing(r for r in rows if len(r) >= 3):
        print(name)


if __name__ == "__main__":
    main()
