# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Show what each open PR still needs on its current head: reviews and checks.

    python3 scripts/coord/gates.py            # PRs updated in the last 3 days
    python3 scripts/coord/gates.py 3043 3055  # these PRs

Reads GitHub through ``gh`` and changes nothing. It is an overview for the
coordinator and the merge lead; ``premerge.sh`` stays the gate. An OK on an
older head reads "old ok" here: premerge decides whether it carries over a clean
master merge. "builder fixes" means the NOT OK is on this head; "re-check this
head" means the reviewer is up. A script cannot tell whether a PR touches a trust boundary, so a
code PR with no security verdict says "security: settle", never "ready".
"""

import argparse
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from ci_required import missing
from verdicts import verdicts

REPO = "MLHaoChang/pypsa-eur"
REVIEWS = ("GK", "SECOND PASS", "SECURITY", "UX")
CODE = re.compile(r"^(gridspine/|pypsa-gui/|scripts/(?!coord/))")
# Every gate file, a test too, always needs a GK OK (owner decision GATE-FILES-1).
GATE = re.compile(
    r"^(templates/agent-coordination/files/)?"
    r"((\.|dot-)github/(workflows|scripts)/|scripts/coord/|(\.|dot-)claude/(hooks/|settings\.json$))"
)
SCREEN = re.compile(r"^pypsa-gui/frontend/src/")
TEST = re.compile(
    r"(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|_test\.py$|conftest\.py$|\.test\.tsx?$"
)
GOOD = ("success", "skipped")  # as premerge.sh


def review_states(markers, head):
    """{review: "ok" | "NOT OK" | "old ok" | "old NOT OK" | "-"}; the last of each kind counts."""
    states = dict.fromkeys(REVIEWS, "-")
    for who, verdict, sha in markers:
        word = "ok" if verdict == "OK" else verdict
        states[who] = word if head.startswith(sha) else f"old {word}"
    return states


def ci_state(runs):
    """``runs``: (status, conclusion, name, id); the newest run of a name counts."""
    latest = {n: (s, c) for s, c, n, _ in sorted(runs, key=lambda r: r[3])}
    failed = [n for n, (s, c) in latest.items() if s == "completed" and c not in GOOD]
    if failed:
        return "failed: " + ", ".join(sorted(failed))
    rows = [(s, c, n) for n, (s, c) in latest.items()]
    if not rows or missing(rows) or any(s != "completed" for s, _, _ in rows):
        return "running"
    return "ok"


def needs(files, states, ci):
    """What still stands between this head and premerge, as short phrases."""
    code = [f for f in files if CODE.match(f) and not TEST.search(f)]
    required = {"GK", "SECOND PASS"} if code else set()
    gate = any(GATE.match(f) for f in files)
    if gate:
        required |= {"GK", "SECURITY"}
    if any(SCREEN.match(f) for f in code):
        required.add("UX")
    out = []
    for who in REVIEWS:
        state = states[who]
        if state == "NOT OK":
            out.append(f"{who}: builder fixes")
        elif state.startswith("old"):
            out.append(f"{who}: re-check this head")
        elif state == "-" and who in required:
            out.append(f"{who}: first review")
    if code and not gate and states["SECURITY"] == "-":
        out.append("SECURITY: settle whether it is needed")
    if ci != "ok":
        out.append(f"CI {ci}")
    return out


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
    states = review_states(verdicts(comments, logins), head)
    ci = ci_state((r["status"], r["conclusion"], r["name"], r["id"]) for r in runs)
    return head, states, ci, needs(files, states, ci)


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
                head, states, ci, left = job.result()
            except (RuntimeError, KeyError, ValueError) as exc:
                failed = 1
                print(f"  NOT READ: {exc}")
                continue
            print(f"  @{head}  " + "  ".join(f"{w}={s}" for w, s in states.items()))
            print(
                "  needs: "
                + ("; ".join(left) if left else "nothing here; run premerge.sh")
            )
    return failed


if __name__ == "__main__":
    sys.exit(main())
