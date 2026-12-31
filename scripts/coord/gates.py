# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Show what each open PR still needs on its current head: reviews and checks.

    python3 scripts/coord/gates.py            # PRs updated in the last 3 days
    python3 scripts/coord/gates.py 3043 3055  # these PRs

Reads GitHub through ``gh``. It is an overview for the coordinator and the
merge lead; ``premerge.sh`` stays the gate. An OK on an older head reads
"carried ok" when ``carries.py`` says it holds (commits are fetched), and
"old ok" otherwise, always on a gate-file PR. A head that merged a batch "waits
for batch ... to land" until that batch is on the base branch, whatever the OKs
say. "builder fixes" means the NOT OK is on this head; "re-check this
head" means the reviewer is up. A script cannot tell whether a PR touches a trust boundary, so a
code PR with no security verdict says "security: settle", never "ready". Neither do the
file names show an executable or a link among the notes, which premerge.sh does not take
for a note.
"""

import argparse
import functools
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from batch_check import BASE, own_comparison
from boundary import asks
from carries import batch_waits, carries
from ci_required import check_name, label_skip, missing
from gate_files import (
    asks_security,
    is_code,
    is_gate_file,
    is_partly_gate,
    required,
)
from verdicts import UNKNOWN, verdicts

REPO = "MLHaoChang/pypsa-eur"
REVIEWS = ("GK", "SECOND PASS", "SECURITY", "UX", "FINANCE")
ON_ANY_HEAD = ("FINANCE",)  # an OK on an older head stays good, as in premerge.sh
GOOD = ("success", "skipped")  # as premerge.sh
UNTESTED = "own tests skipped, needs the batch's full test"


def review_states(markers, head):
    """{review: "ok" | "NOT OK" | "old ok" | "old NOT OK" | "-"}; the last of each kind counts."""
    states = dict.fromkeys(REVIEWS, "-")
    for who, verdict, sha in markers:
        word = "ok" if verdict == "OK" else verdict
        states[who] = word if head.startswith(sha) else f"old {word}"
    return states


def ci_state(runs):
    """
    ``runs``: (status, conclusion, name, id); the newest run of a name counts.

    Runs the label ``lands-in-batch`` skipped or ended follow ``ci_required.py``.
    """
    runs = list(runs)
    drop, untested = label_skip(runs)
    latest = {}
    for status, conclusion, name, run_id in sorted(runs, key=lambda r: r[3]):
        name = check_name(name)
        # A skipped run never stands in for one that ran.
        if run_id not in drop and (
            conclusion != "skipped" or latest.get(name, ("", "skipped"))[1] == "skipped"
        ):
            latest[name] = (status, conclusion)
    failed = [n for n, (s, c) in latest.items() if s == "completed" and c not in GOOD]
    if failed:
        return "failed: " + ", ".join(sorted(failed))
    if untested:
        return UNTESTED
    rows = [(s, c, n) for n, (s, c) in latest.items()]
    if not rows or missing(rows) or any(s != "completed" for s, _, _ in rows):
        return "running"
    return "ok"


def needs(files, states, ci, waits=(), asked=None):
    """What still stands between this head and premerge, as short phrases."""
    need = required(files, asked=asked)  # as premerge.sh
    out = []
    for who in REVIEWS:
        state = states[who]
        if state == "NOT OK":
            out.append(f"{who}: builder fixes")
        elif state == "old ok" and who in ON_ANY_HEAD:
            continue
        elif state.startswith("old"):
            out.append(f"{who}: re-check this head")
        elif state == "-" and who in need:
            why = f" ({need[who]})" if who == "SECURITY" and asked else ""
            out.append(f"{who}: first review{why}")
    if UNKNOWN in states:
        out.append("unreadable NOT OK: edit that comment")
    if any(is_code(f) for f in files) and "SECURITY" not in need:
        if states["SECURITY"] == "-":
            out.append(
                "SECURITY: not named by the rule; ask by hand if it is at a trust boundary"
            )
    if "SECURITY" not in need and any(is_partly_gate(f) for f in files):
        # premerge.sh compares the contents; the names alone cannot show it.
        out.append("SECURITY: needed if test settings or package sources changed")
    if ci != "ok":
        out.append(ci if ci == UNTESTED else f"CI {ci}")
    return out + list(waits)


def notes(states, markers):
    """What the merge lead should know and nothing waits for."""
    last = {who: sha for who, _, sha in markers}
    return [
        f"{who} OK is for @{last[who]}, not the current head"
        for who in ON_ANY_HEAD
        if states[who] in ("old ok", "carried ok")
    ]


def git_ok(*args):
    return subprocess.run(["git", *args], capture_output=True).returncode == 0


@functools.cache
def fetch_targets(base):
    """Current base branch and batch branches, fetched once."""
    return git_ok(
        "fetch",
        "-q",
        "--prune",
        "origin",
        f"+refs/heads/{base}:refs/remotes/origin/{base}",
        "+refs/heads/claude/batch-*:refs/remotes/origin/claude/batch-*",
    )


def commits_here(number, shas):
    """Fetch the PR's head unless every commit is here; True when all are."""
    commits = [f"{sha}^{{commit}}" for sha in shas]
    if all(git_ok("cat-file", "-e", c) for c in commits):
        return True
    git_ok("fetch", "-q", "origin", f"refs/pull/{number}/head")
    return all(git_ok("cat-file", "-e", c) for c in commits)


def waiting(number, head, branch, base):
    """The lines that hold the head for a merged batch; a batch PR has none."""
    if branch.startswith("claude/batch-"):
        return []
    unread = ["batch wait not checked"]
    if not (fetch_targets(base) and commits_here(number, [head])):
        return unread
    try:
        return batch_waits(
            head,
            f"refs/remotes/origin/{base}",
            base,
            "refs/remotes/origin/claude/batch-*",
            repo=REPO,
        )
    except (RuntimeError, OSError):
        return unread


def carried(states, markers, files, number, head, branch, base):
    """
    ``states`` with each "old ok" that ``carries.py`` holds as "carried ok".

    On a batch PR, which waits for no batch, a batch merge carries no OK.
    """
    own_batch = branch.startswith("claude/batch-")
    last = {who: sha for who, _, sha in markers}
    old = {who: last[who] for who, state in states.items() if state == "old ok"}
    gate = any(is_gate_file(f) or is_partly_gate(f) for f in files)
    if not old or gate or not fetch_targets(base):
        return states
    commits_here(number, [head, *old.values()])
    out = dict(states)
    for who, sha in old.items():
        try:
            held, _ = carries(
                sha,
                head,
                f"refs/remotes/origin/{base}",
                base,
                None if own_batch else "refs/remotes/origin/claude/batch-*",
                repo=REPO,
            )
        except (RuntimeError, OSError):
            continue
        if held:
            out[who] = "carried ok"
    return out


def boundary_of(number, head, files):
    """``(file, why)`` as premerge.sh finds it: its two sides, against ``BASE``."""
    if any(is_gate_file(f) for f in files):
        return None  # the gate rule asks
    unread = ("the changed lines", "not read")
    if not (fetch_targets(BASE) and commits_here(number, [head])):
        return unread
    try:
        sides = own_comparison(head, f"refs/remotes/origin/{BASE}")
        return asks(*sides, asks_security)
    except (SystemExit, OSError, subprocess.CalledProcessError):
        return unread


def gh(path):
    done = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{path}: {done.stderr.strip()[:200]}")
    return json.loads(done.stdout)


def pages(path, key=None):
    """Every page: ``gh api --paginate`` can stop silently after the first."""
    rows, page = [], 1
    while True:
        got = gh(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        got = got[key] if key else got
        rows += got
        if len(got) < 100:
            return rows
        page += 1


def names(files):
    """Changed paths, a renamed file under both its names."""
    return [f[k] for f in files for k in ("filename", "previous_filename") if f.get(k)]


def read(pr):
    number, head = pr["number"], pr["head"]["sha"]
    base = f"repos/{REPO}"
    files = names(pages(f"{base}/pulls/{number}/files"))
    comments = [
        json.dumps({"login": (c["user"] or {}).get("login"), "body": c["body"] or ""})
        for c in pages(f"{base}/issues/{number}/comments")
    ]
    runs = pages(f"{base}/commits/{head}/check-runs", "check_runs")
    configured = os.environ.get("PREMERGE_REVIEWER_LOGINS")
    # Without a list, only the repository owner's comments count as verdicts.
    logins = (
        set(configured.split())
        if configured is not None
        else {pr["base"]["repo"]["owner"]["login"]}
    )
    markers = list(verdicts(comments, logins))
    states = review_states(markers, head)
    ci = ci_state((r["status"], r["conclusion"], r["name"], r["id"]) for r in runs)
    return head, states, markers, files, ci


def main():
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("prs", nargs="*", type=int)
    parser.add_argument("--days", type=float, default=3)
    args = parser.parse_args()
    if args.prs:
        prs = [gh(f"repos/{REPO}/pulls/{n}") for n in args.prs]
    else:
        since = datetime.now(UTC) - timedelta(days=args.days)
        prs = [
            p
            for p in pages(f"repos/{REPO}/pulls?state=open")
            if datetime.fromisoformat(p["updated_at"].replace("Z", "+00:00")) >= since
        ]
    failed = 0
    with ThreadPoolExecutor(8) as pool:
        jobs = [(pr, pool.submit(read, pr)) for pr in prs]
        for pr, job in jobs:
            print(
                f"#{pr['number']} {pr['title'][:70]}{' (draft)' if pr['draft'] else ''}"
            )
            try:
                head, states, markers, files, ci = job.result()
                names = pr["head"]["ref"], pr["base"]["ref"]
                states = carried(states, markers, files, pr["number"], head, *names)
                waits = waiting(pr["number"], head, *names)
                asked = boundary_of(pr["number"], head, files)
                left = needs(files, states, ci, waits, asked)
            except (RuntimeError, KeyError, ValueError) as exc:
                failed = 1
                print(f"  NOT READ: {exc}")
                continue
            print(f"  @{head}  " + "  ".join(f"{w}={s}" for w, s in states.items()))
            print(
                "  needs: "
                + ("; ".join(left) if left else "nothing here; run premerge.sh")
            )
            for note in notes(states, markers):
                print(f"  note: {note}")
    return failed


if __name__ == "__main__":
    sys.exit(main())
