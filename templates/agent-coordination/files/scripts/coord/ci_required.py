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

The backend tests must have run, not only have a green name. On a full run, "GUI
backend" counts with every "GUI backend shard i/N" and the QA job beside it, none of
them skipped. On a PR that is not a batch, "GUI backend (affected tests only)" stands in
for them: enough to join a batch, never enough to merge (batch_check.py asks for the
full run). Whether a check that did run failed is for the caller to report.

    python3 scripts/coord/ci_required.py < runs.tsv
"""

import re
import sys

CHANGES = "Changes"
AFTER_CHANGES = ("GUI backend", "GUI frontend")
AFFECTED_ONLY = "GUI backend (affected tests only)"  # test.yaml's name
BACKEND_QA = "GUI backend pilot gate and QA drivers"
SHARD = re.compile(r"GUI backend shard (\d+)/(\d+)")


def backend_missing(ran):
    """The checks of a full backend run that are not among the names in ``ran``."""
    totals = {int(m[2]) for n in ran if (m := SHARD.fullmatch(n))}
    shards = [f"GUI backend shard {i}/{n}" for n in totals for i in range(1, n + 1)]
    need = ["GUI backend", *(sorted(shards) or ["GUI backend shards"]), BACKEND_QA]
    return [n for n in need if n not in ran]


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
    ran = {r[2] for r in runs if r[1] != "skipped"}
    if AFFECTED_ONLY in ran:
        out = []
    elif "GUI backend" in ran:
        out = backend_missing(ran)
    else:
        out = ["GUI backend"]
    return out if "GUI frontend" in by_name else [*out, "GUI frontend"]


def main():
    rows = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
    for name in missing(r for r in rows if len(r) >= 3):
        print(name)


if __name__ == "__main__":
    main()
