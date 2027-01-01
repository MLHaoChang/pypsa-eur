# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Name the check runs a head must have before "all success" can be believed.

``premerge.sh`` and ``ciwait.sh`` pipe the head's check runs in as tab-separated
``status conclusion name`` lines and read the missing names, one per line. The
main Test workflow creates its check runs in stages, so a head can show only the
quick checks, all green, for a while (coord-tooling issue 01, #1947 and #1949).

A backend check that was skipped or ended before it ran is shown under its name
expression from test.yaml, not as "GUI backend"; ``check_name`` reads that.

Nothing is required until the head has any check run. Then the "Changes" job
must exist; once it has completed, "GUI backend" and "GUI frontend" must exist
too (a job skipped for lack of changes still has a check run, and the Changes
job's outputs are not in the check-runs API, so both are always required).

The backend tests must have run, not only have a green name. On a full run, "GUI
backend" counts with every "GUI backend shard i/N" and the QA job beside it, none of
them skipped. On a PR that is not a batch, "GUI backend (affected tests only)" stands in
for them: enough to join a batch, never enough to merge (batch_check.py asks for the
full run). Whether a check that did run failed is for the caller to report.

The gridspine suite runs in "Gridspine shard i/N" jobs, and "Gridspine" sums them
up. Once any of them ran, "Gridspine" and every i/N must have run too. A head from
before the shards, or with nothing for the suite to test, has none of them.

    python3 scripts/coord/ci_required.py < runs.tsv

The label ``lands-in-batch`` makes the Test workflow skip itself, and putting it on
ends a run in progress. ``--label-skip`` reads that (the last column is the id):
``drop <id>`` names a cancelled run that says nothing, ``untested`` says this head
was not tested. A cancelled check says nothing once a later one passed it, or once a
later run passed "Changes", has the frontend check and the backend tests, and
has that check too. A cancelled check of another workflow stays until it passes.
A skipped run never stands in for one that ran, and a failure is never dropped.

    python3 scripts/coord/ci_required.py --label-skip < runs.tsv

The independent Quick checks must both pass if the exact head has their workflow.
An older member may be ready, but the head that lands it must have the workflow
and both successful jobs. An unreadable head always blocks.
"""

import argparse
import re
import subprocess
import sys

CHANGES = "Changes"
AFTER_CHANGES = ("GUI backend", "GUI frontend")
AFFECTED_ONLY = "GUI backend (affected tests only)"  # test.yaml's name
BACKEND_QA = "GUI backend pilot gate and QA drivers"
SHARD = re.compile(r"GUI backend shard (\d+)/(\d+)")
GRIDSPINE_SHARD = re.compile(r"Gridspine shard (\d+)/(\d+)")
# How test.yaml's name starts, now and on heads from before CI-FULL-1.
RAW_BACKEND = ("needs.changes.outputs.full ", "needs.changes.outputs.gui_backend ")
QUICK_WORKFLOW = ".github/workflows/quick-checks.yaml"
QUICK_CHECKS = ("Quick checks: app build", "Quick checks: lists")


def head_has_quick_workflow(head, remote=None):
    """Read the exact tree, fetching that object if the CI watcher lacks it."""
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head):
        raise ValueError(f"invalid check-run head: {head}")
    cmd = [
        "git",
        "--no-replace-objects",
        "ls-tree",
        "--full-tree",
        head,
        "--",
        QUICK_WORKFLOW,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode and remote:
        fetched = subprocess.run(
            [
                "git",
                "fetch",
                "--quiet",
                "--no-tags",
                "--no-write-fetch-head",
                "--",
                remote,
                head,
            ],
            capture_output=True,
        )
        if fetched.returncode == 0:
            result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"cannot read the workflow tree at {head}")
    if result.stdout and not result.stdout.startswith(("100644 blob ", "100755 blob ")):
        raise ValueError(f"{QUICK_WORKFLOW} at {head} is not a regular file")
    return bool(result.stdout)


def quick_checks_needed(runs, *, has_workflow, landing):
    """Required workflow or jobs still outstanding on the supplied head."""
    if not has_workflow:
        return [QUICK_WORKFLOW] if landing else []
    latest = {}
    for status, conclusion, name, run_id in runs:
        if name in QUICK_CHECKS and run_id > latest.get(name, (-1, ""))[0]:
            latest[name] = (run_id, (status, conclusion))
    return [
        name
        for name in QUICK_CHECKS
        if latest.get(name, (-1, ""))[1] != ("completed", "success")
    ]


def check_name(name):
    """The backend check under its name, also when it shows the raw expression."""
    if name.removeprefix("${{").lstrip().startswith(RAW_BACKEND):
        return "GUI backend"
    return name


def backend_missing(ran):
    """The checks of a full backend run that are not among the names in ``ran``."""
    totals = {int(m[2]) for n in ran if (m := SHARD.fullmatch(n))}
    shards = [f"GUI backend shard {i}/{n}" for n in totals for i in range(1, n + 1)]
    need = ["GUI backend", *(sorted(shards) or ["GUI backend shards"]), BACKEND_QA]
    return [n for n in need if n not in ran]


def suite_missing(ran):
    """As ``backend_missing``, but the affected tests stand in for the full run."""
    if AFFECTED_ONLY in ran:
        return []
    return backend_missing(ran) if "GUI backend" in ran else ["GUI backend"]


def gridspine_missing(ran):
    """The gridspine checks that the shards among the names in ``ran`` ask for."""
    totals = {int(m[2]) for n in ran if (m := GRIDSPINE_SHARD.fullmatch(n))}
    if not totals:
        return []
    shards = [f"Gridspine shard {i}/{n}" for n in totals for i in range(1, n + 1)]
    return [n for n in ["Gridspine", *sorted(shards)] if n not in ran]


def missing(runs):
    """``runs``: iterable of (status, conclusion, name). Return the missing names."""
    runs = [(r[0], r[1], check_name(r[2])) for r in runs]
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
    if skipped == len(changes):  # the label's doing: label_skip says "untested"
        return [n for n in AFTER_CHANGES if n not in by_name]
    ran = {r[2] for r in runs if r[1] != "skipped"}
    out = [*suite_missing(ran), *gridspine_missing(ran)]
    frontend = sum(r[2] == "GUI frontend" for r in runs)
    return out if frontend > skipped else [*out, "GUI frontend"]


def repeated(name, later):
    """
    Whether a run whose check names are ``later`` has the cancelled check ``name``.

    A run ended early shows expressions unfilled and "Integration" for
    "Integration (ubuntu)".
    """
    return "${{" in name or any(n == name or n.startswith(f"{name} (") for n in later)


def label_skip(runs):
    """``runs``: (status, conclusion, name, id). Return (ids to drop, untested)."""
    runs = [(r[0], r[1], check_name(r[2]), int(r[3])) for r in runs]
    passed = {}
    for _, conclusion, name, run_id in runs:
        if conclusion == "success":
            passed[name] = max(run_id, passed.get(name, 0))
    # A check that never ran shows no form of its name, so the affected tests pass it.
    passed["GUI backend"] = max(
        passed.get(n, 0) for n in ("GUI backend", AFFECTED_ONLY)
    )
    cancelled = [r for r in runs if r[1] == "cancelled"]
    # Cancelled, then run again and passed: the later run counts.
    drop = {r[3] for r in cancelled if passed.get(r[2], 0) > r[3]}
    # The next run can split the affected tests over another number of jobs.
    jobs = [r for r in cancelled if r[2].startswith("GUI backend affected tests ")]
    drop |= {r[3] for r in jobs if passed.get(AFFECTED_ONLY, 0) > r[3]}
    changes = [r[1] for r in runs if r[2] == CHANGES]
    if "skipped" not in changes:
        return drop, False
    # A run ended early leaves checks no later one passes: a later full run counts.
    for _, conclusion, name, start in runs:
        if name != CHANGES or conclusion != "success":
            continue
        later = [r for r in runs if r[3] > start]
        ran = {r[2] for r in later if r[1] != "skipped"}
        complete = not suite_missing(ran) and not gridspine_missing(ran)
        if complete and any(r[2] == "GUI frontend" for r in later):
            names = {r[2] for r in later}
            drop |= {r[3] for r in cancelled if r[3] < start and repeated(r[2], names)}
    cut = {r[3] for r in cancelled} - drop
    return drop | cut, bool(cut) or all(c == "skipped" for c in changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--label-skip", action="store_true")
    mode.add_argument("--quick-checks", choices=("own", "landing"))
    parser.add_argument("--head")
    parser.add_argument("--remote")
    parser.add_argument(
        "--adopted-base",
        help="require the workflow at landing after a scaffold repository adopts it",
    )
    args = parser.parse_args()
    rows = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
    if args.label_skip:
        drop, untested = label_skip((*r[:3], r[-1]) for r in rows if len(r) >= 4)
        for run_id in sorted(drop):
            print(f"drop {run_id}")
        if untested:
            print("untested")
        return
    if args.quick_checks:
        if not args.head:
            parser.error("--quick-checks requires --head")
        try:
            has_workflow = head_has_quick_workflow(args.head, args.remote)
            landing = args.quick_checks == "landing"
            if landing and not has_workflow and args.adopted_base:
                landing = head_has_quick_workflow(args.adopted_base)
                base_status = "has" if landing else "also lacks"
                decision = "landing blocked" if landing else "landing allowed"
                print(
                    f"Quick checks: candidate {args.head} lacks {QUICK_WORKFLOW} and "
                    f"base {args.adopted_base} {base_status} it. {decision}.",
                    file=sys.stderr,
                )
            outstanding = quick_checks_needed(
                ((*r[:3], int(r[-1])) for r in rows if len(r) >= 4),
                has_workflow=has_workflow,
                landing=landing,
            )
        except (ValueError, OSError) as error:
            sys.exit(f"Quick checks: {error}")
        for name in outstanding:
            print(name)
        return
    for name in missing(r for r in rows if len(r) >= 3):
        print(name)


if __name__ == "__main__":
    main()
