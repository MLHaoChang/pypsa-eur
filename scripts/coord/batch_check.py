#!/usr/bin/env python3
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Check a batch PR: reviewed PRs merged together, tested once by the full suite.

    scripts/coord/premerge.sh <batch-pr>                     # runs this check
    python3 scripts/coord/batch_check.py --kind <pr>         # prints batch or member

A batch PR's branch starts with ``claude/batch-`` and is in this repository, the rule
test.yaml uses to run everything. One PR alone is a batch of one. This passes only if:

- every first-parent commit since master is a merge whose tree is git's own clean merge
  of its two parents, so nothing was added by hand;
- what each one merges is already in master, or is the current head of exactly one open
  PR against master (a member) that premerge.sh finds fully reviewed;
- a member's merge changes only files that the member's own comparison with master
  shows, because its reviews are for those. Lines it removes there and not in that
  comparison are listed as a NOTICE, which does not change the result;
- the tree its full run tested is the tree that lands: it holds current master, or
  it was built on the head of an earlier batch that has landed since, and nothing
  about the content differs (SAME-TREE-1). Then all of: a merge base with master
  whose tree is master's tree; and every first-parent commit of master it does not
  hold merges into its head as the head's own tree, so a run started while master
  stood there tested the same content. A shallow clone fetches its history first
  (premerge.sh's own fetch cuts it) and blocks if it still lacks some;
- a member's commit that is also on the first-parent history of open PRs belongs to
  one of them, and that one is merged by the batch or has landed. It is one that holds
  no other's head, and of several such the lowest number. A head that an earlier merge
  already brought makes no merge of its own, so the lower PR is merged first. Once the
  lower PR is closed, its commits count as the upper PR's own. Not seen: commits a PR
  has rewritten since, and which of two PRs is the lower one when neither holds the
  other's head;
- every gate file that lands was changed by a member, exactly as on that member's reviewed
  head: two members, or a member and master, cannot combine into an unreviewed version;
- the batch PR's own latest run of the Test workflow ran every shard, the QA job and
  both browser journeys, and all passed. A manual run does not count.

A PR must not be judged by its own version of these scripts, so premerge.sh takes them
from current master into a folder of their own. This one refuses to run anywhere else.

Environment: PREMERGE_REMOTE, PREMERGE_BASE and PREMERGE_REPO as in premerge.sh.
  PREMERGE_WAIVE       "#<pr> GK: <reason>; #<pr> SECOND PASS: <reason>": each waiver
                       names its member PR; one for the whole batch is refused
  PREMERGE_ALLOW_FORK  numbers of the member PRs from a fork to accept
"""

import json
import os
import re
import subprocess
import sys
from collections import Counter
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from ci_required import backend_missing  # noqa: E402
from gate_files import changes, gate_files, gate_part  # noqa: E402
from verdicts import verdicts  # noqa: E402

REPO = os.environ.get("PREMERGE_REPO", "MLHaoChang/pypsa-eur")
REMOTE = os.environ.get("PREMERGE_REMOTE", "origin")
BASE = os.environ.get("PREMERGE_BASE", "master")
BATCH_PREFIX = "claude/batch-"
WORKFLOW = ".github/workflows/test.yaml"
JOURNEYS = ("GUI owner journeys (browser)", "GUI template journeys (browser)")
SHOWN = 10  # removed lines listed per file
WAIVER = re.compile(r"#(\d+)\s+((?:GK|UX|SECOND PASS):.*\S)")
HOLDS = re.compile(r"HOLDS #(\d+) #(\d+) @([0-9a-f]{40}):\s*(\S.*)")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


def gh(path):
    out = subprocess.run(
        ["gh", "api", f"repos/{REPO}/{path}"],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(out.stdout)


def gh_pages(path, key=None):
    out, page = [], 1
    while True:
        got = gh(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        got = got[key] if key else got
        out += got
        if len(got) < 100:
            return out
        page += 1


def git(*args, check=True):
    res = subprocess.run(["git", *args], capture_output=True, text=True)
    if check and res.returncode:
        raise SystemExit(f"git {' '.join(args)}: {res.stderr.strip()}")
    return res


def in_repo(pr):
    return ((pr["head"].get("repo") or {}).get("full_name") or "") == REPO


def is_batch(pr):
    return pr["head"]["ref"].startswith(BATCH_PREFIX) and in_repo(pr)


def member_pr(sha):
    """The open PR against master whose head is ``sha``, or why there is none."""
    numbers = {
        p["number"]
        for p in gh_pages(f"commits/{sha}/pulls")
        if p["state"] == "open" and p["head"]["sha"] == sha and not is_batch(p)
    }
    prs = [gh(f"pulls/{n}") for n in sorted(numbers)]  # as GitHub has them right now
    prs = [
        p
        for p in prs
        if p["state"] == "open" and p["head"]["sha"] == sha and p["base"]["ref"] == BASE
    ]
    if len(prs) != 1:
        return None, f"is the current head of {len(prs)} open PRs against {BASE}, not 1"
    return prs[0], None


def own_comparison(sha, master):
    """The two sides premerge.sh compares for this member: its reviews are for those."""
    bases = git("merge-base", "--all", master, sha).stdout.split()
    alone = git("merge-tree", "--write-tree", master, sha, check=False)
    tree = git("rev-parse", f"{sha}^{{tree}}").stdout.strip()
    merged = None if alone.returncode else alone.stdout.split("\n")[0]
    if merged == tree:
        return master, sha
    if merged and len(bases) > 1:
        return master, merged
    return git("merge-base", master, sha).stdout.strip(), sha


def removed_lines(old, new, name):
    """How often ``git diff old new`` takes each line out of the file ``name``."""
    options = ("-U0", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv")
    res = subprocess.run(
        ["git", "diff", *options, old, new, "--", f":(literal){name}"],
        check=True,
        capture_output=True,
    )
    lines = res.stdout.decode(errors="replace").split("\n")
    ends = (i for i, line in enumerate(lines) if line.startswith("@@"))
    start = next(ends, len(lines))  # the header's own "---" line is above it
    return Counter(line[1:] for line in lines[start:] if line.startswith("-"))


def print_removals(number, before, commit, own):
    """List what this merge takes out and the member's own comparison does not show."""
    found = {}
    for name in changes(before, commit):
        extra = removed_lines(before, commit, name) - removed_lines(*own, name)
        if extra:
            found[name] = list(extra.elements())
    if not found:
        return
    print(f"  NOTICE: #{number} removes lines its own comparison does not show:")
    for name, lines in found.items():
        print(f"    {printable(name)}: {len(lines)} line(s)")
        for line in lines[:SHOWN]:
            print(f"      - {printable(line)[:100]}")
        if len(lines) > SHOWN:
            print(f"      and {len(lines) - SHOWN} more")
    print(f"    read: git diff {before} {commit}")


def printable(text):
    """The text of a PR without the characters that could move the cursor."""
    return "".join(c if c.isprintable() else "?" for c in text)


def read_history(head, master):
    """``(member PRs, problems)`` from the first-parent commits since master."""
    members, problems = [], []
    lines = git(
        "rev-list", "--first-parent", "--reverse", "--parents", f"{master}..{head}"
    ).stdout.splitlines()
    for line in lines:
        commit, *parents = line.split()
        if len(parents) != 2:
            problems.append(
                f"{commit[:10]} is a direct commit, not a merge of a member"
            )
            continue
        clean = git("merge-tree", "--write-tree", *parents, check=False)
        tree = git("rev-parse", f"{commit}^{{tree}}").stdout.strip()
        if clean.returncode or clean.stdout.split("\n")[0] != tree:
            problems.append(
                f"{commit[:10]} is not a clean merge: something was changed by hand"
            )
            continue
        if (
            git(
                "merge-base", "--is-ancestor", parents[1], master, check=False
            ).returncode
            == 0
        ):
            print(f"  {commit[:10]} merges {BASE}")
            continue
        pr, why = member_pr(parents[1])
        if why:
            problems.append(f"{commit[:10]} merges {parents[1]}, which {why}")
            continue
        print(f"  {commit[:10]} merges #{pr['number']} @{parents[1]}")
        own = own_comparison(parents[1], master)
        print_removals(pr["number"], parents[0], commit, own)
        shown = changes(*own)
        unseen = next((n for n in changes(parents[0], commit) if n not in shown), None)
        if unseen:
            problems.append(
                f"#{pr['number']} changes {unseen} here, which its own comparison with "
                f"{BASE} does not show: land what it was built on, then merge {BASE} "
                f"into it, or merge {BASE} into the batch before this member"
            )
        members.append(pr)
    if not members and not problems:
        problems.append("the batch holds no member PR")
    return members, problems


def open_prs():
    """Every open PR that is not a batch, drafts too."""
    return [p for p in gh_pages("pulls?state=open") if not is_batch(p)]


def read_holds(body):
    """``({(member, other PR): [(sha, reason)]}, problems)`` from a batch PR's text."""
    held, problems, fence = {}, [], None
    for line in re.sub(r"<!--.*?(-->|\Z)", "<>", body, flags=re.S).splitlines():
        mark = FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and line.strip() == mark[1]:
                fence = None
        elif mark:
            fence = mark[1]
        elif line.startswith("HOLDS #"):
            if found := HOLDS.fullmatch(line.rstrip()):
                pair = int(found[1]), int(found[2])
                held.setdefault(pair, []).append((found[3], found[4]))
            else:
                problems.append(f"{line!r} is not a HOLDS #N #N @<40-char sha>: line")
    return held, problems


def reviews_at(number, sha, master, tree):
    """``(its reviewers, None)`` when #number's reviews are complete at sha, or why."""
    logins = os.environ.get("PREMERGE_REVIEWER_LOGINS", REPO.split("/")[0]).split()
    try:
        script = str(HERE / "gate_files.py")
        run = [sys.executable, "-I", script, *own_comparison(sha, master), tree]
        rows = subprocess.run(run, check=True, capture_output=True, text=True).stdout
        notes = [
            json.dumps({"login": (c["user"] or {}).get("login"), "body": c["body"]})
            for c in gh_pages(f"issues/{number}/comments")
        ]
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        return None, f"#{number}'s reviews could not be read"
    ok, no = {}, {}
    for at, (who, verdict, on) in enumerate(verdicts(notes, logins), 1):
        if verdict == "NOT OK":
            no[who] = at
        elif on == sha:
            ok[who] = at
    # An OK on another head does not undo a NOT OK.
    if refused := [who for who in no if no[who] > ok.get(who, 0)]:
        return None, f"{', '.join(refused)} NOT OK on #{number}"
    asked = [row.split("\t")[0] for row in rows.splitlines()]
    skip = ("GATE", "UNREAD")  # not reviewers
    if missing := [who for who in asked if who not in skip and who not in ok]:
        return None, f"no {', '.join(missing)} OK @{sha} on #{number}"
    return ", ".join(ok) or "none asked", None


def left_out(members, master, body, tree):
    """
    Problems with open PRs that members hold commits of and the batch lacks.

    A ``HOLDS`` line of the batch PR's text lets one through, see ``read_holds``.
    """
    try:
        heads = {p["number"]: p["head"]["sha"] for p in open_prs()}
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        return ["GitHub gave no list of the open PRs"]
    numbers = {pr["number"] for pr in members}
    if numbers - set(heads):
        return ["GitHub's list of the open PRs lacks a member of this batch"]
    # A clone that lacks history can give another answer, so fetch all of it first.
    cut = Path(git("rev-parse", "--git-path", "shallow").stdout.strip())
    deepen = ["--unshallow"] if cut.exists() else []
    refs = [f"refs/pull/{n}/head" for n in heads]
    git("fetch", "-q", *deepen, "--no-tags", REMOTE, *refs, check=False)
    chains = {}
    for n, sha in heads.items():
        walk = git("rev-list", "--first-parent", sha, f"^{master}", check=False)
        chain = walk.stdout.split()
        if walk.returncode:
            return [f"#{n}'s head {sha} cannot be fetched"]
        # A clone still cut there does not show where it goes. A root commit is fine.
        if chain and cut.exists() and chain[-1] in cut.read_text().split():
            return [f"#{n}'s history does not reach {BASE}"]
        chains[n] = chain

    @cache
    def holds(upper, lower):
        check = git("merge-base", "--is-ancestor", lower, upper, check=False)
        return check.returncode == 0

    held, problems = read_holds(body)
    needed_pairs = set()
    for m in sorted(numbers):
        needed = {}
        for commit in git("rev-list", heads[m], f"^{master}").stdout.split():
            on = [n for n, chain in chains.items() if commit in chain]
            # Not one that holds another's head: it was built on that one.
            lowest = [
                n
                for n in on
                if not any(
                    heads[o] != heads[n] and holds(heads[n], heads[o]) for o in on
                )
            ]
            if lowest and min(lowest) not in numbers:
                needed.setdefault(min(lowest), set()).add(commit)
        for o, commits in sorted(needed.items()):
            needed_pairs.add((m, o))
            # All on #o's first-parent chain, newest first.
            top = min(chains[o].index(c) for c in commits)
            start = f"#{m} holds commits of open #{o} up to "
            tried = []
            for sha, reason in held.get((m, o), []):
                # Exactly it: an OK on a later commit says nothing about this one alone.
                if sha != chains[o][top]:
                    tried.append(
                        f"@{sha} is not the newest commit of #{o} that is held"
                    )
                    continue
                who, why = reviews_at(o, sha, master, tree)
                if who:
                    print(
                        f"  {start}{sha}: accepted, reviewed there ({who}): "
                        f"{printable(reason)}"
                    )
                    break
                tried.append(why)
            else:
                problems.append(
                    f"{start}{chains[o][top]}, which is not in this batch: add #{o}, "
                    f"merged before #{m} if #{m} holds its head, or land it first"
                    + "".join(f"; HOLDS refused: {why}" for why in tried)
                )
    problems += [
        f"HOLDS #{m} #{o} is not needed" for m, o in held if (m, o) not in needed_pairs
    ]
    return problems


def unreviewed_gate_files(members, head, master):
    """Gate files that would land in another version than the member's reviewed one."""
    landed = git("merge-tree", "--write-tree", master, head, check=False)
    if landed.returncode:
        return [f"the batch does not merge cleanly with {BASE}"]
    tree = landed.stdout.split("\n")[0]
    problems, changed = [], set()
    for pr in members:
        sha = pr["head"]["sha"]
        # From the merge base on purpose, not as premerge.sh compares: it is stricter.
        # One of several bases would show gate files that came in through another.
        bases = git("merge-base", "--all", master, sha).stdout.split()
        sides = own_comparison(sha, master) if len(bases) > 1 else (bases[0], sha)
        own = gate_files(*sides)
        changed.update(own)
        problems += [
            f"#{pr['number']}: {name} would land in a version nobody reviewed"
            for name in own
            if gate_part(tree, name) != gate_part(sha, name)
        ]
    # A merge follows renames, so a member's edit can land under another name.
    problems += [
        f"{name} would change, but no member changes a file of that name"
        for name in gate_files(master, tree)
        if name not in changed
    ]
    return problems


def read_waivers(text, members):
    """``({member number: its waivers}, problems)``"""
    out, problems = {}, []
    for entry in filter(None, (e.strip() for e in text.split(";"))):
        found = WAIVER.fullmatch(entry)
        if not found or int(found[1]) not in members:
            problems.append(
                f"waiver {entry!r} does not name a member as '#<pr> GK: <reason>'"
            )
            continue
        out.setdefault(int(found[1]), []).append(found[2])
    return {n: "; ".join(entries) for n, entries in out.items()}, problems


def reviewed(pr, waiver, tree):
    """
    Whether premerge.sh finds the member's reviews complete on this exact head.

    ``tree`` is the batch: a member's new part that the batch uses needs a SECOND PASS
    again (ONE-READER-1).
    """
    env = {
        **os.environ,
        "PREMERGE_WAIVE": waiver,
        "PREMERGE_EXPECT_HEAD": pr["head"]["sha"],
        "PREMERGE_TREE": tree,
    }
    env.pop("PREMERGE_HEAD_REF", None)
    res = subprocess.run(
        ["bash", str(HERE / "premerge.sh"), "--verdicts", str(pr["number"])],
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    print("".join(f"  {line}\n" for line in res.stdout.splitlines()), end="")
    return res.returncode == 0


def ci_problems(runs, jobs_of, branch):
    """What is missing from the batch PR's own latest run of the Test workflow."""
    own = [
        r
        for r in runs
        if r["event"] == "pull_request"
        and r["path"].split("@")[0] == WORKFLOW
        and r["head_branch"] == branch
        and (r.get("head_repository") or {}).get("full_name") == REPO
        # A label put on the batch PR starts a run whose jobs all skip.
        and r.get("conclusion") != "skipped"
    ]
    if not own:
        return ["no pull_request run of the Test workflow on this head"]
    run = max(own, key=lambda r: r["run_number"])
    print(f"  run {run['id']}, attempt {run['run_attempt']}")
    if run["status"] != "completed":
        return [f"run {run['id']} has not completed"]
    jobs = jobs_of(run["id"])
    not_passed = {j["name"] for j in jobs if j["conclusion"] != "success"}
    passed = {j["name"] for j in jobs} - not_passed
    missing = backend_missing(passed) + [n for n in JOURNEYS if n not in passed]
    return [f"{name} did not run and pass" for name in missing]


def not_tested_as_landed(master, head):
    """Why a head without current master may not land, or "" when it may."""
    # A clone that lacks history can give another answer, so fetch all of it first.
    cut = Path(git("rev-parse", "--git-path", "shallow").stdout.strip())
    if cut.exists():
        git("fetch", "-q", "--unshallow", "--no-tags", REMOTE, BASE, head, check=False)
        both = git("rev-list", master, head).stdout.split()
        if cut.exists() and set(both) & set(cut.read_text().split()):
            return "(a) the clone lacks history"
    bases = git("merge-base", "--all", master, head).stdout.split()
    if not bases:
        return "(a) no merge base with it"
    trees = git("rev-parse", *(f"{c}^{{tree}}" for c in [master, *bases])).stdout
    top, *of_bases = trees.split()
    same = next((c for c, tree in zip(bases, of_bases) if tree == top), None)
    if not same:
        return f"(b) no merge base has {BASE}'s content"
    tree = git("rev-parse", f"{head}^{{tree}}").stdout.strip()
    since = git("rev-list", "--first-parent", master, "--not", head).stdout.split()
    for commit in since:
        merged = git("merge-tree", "--write-tree", commit, head, check=False)
        if merged.returncode or merged.stdout.split("\n")[0] != tree:
            return f"(c) with {BASE} at {commit} the tested content was another"
    return ""


def check(number):
    git("fetch", "-q", REMOTE, f"+refs/heads/{BASE}:refs/remotes/{REMOTE}/{BASE}")
    master = git("rev-parse", f"refs/remotes/{REMOTE}/{BASE}").stdout.strip()
    if Path(os.environ.get("PREMERGE_SCRIPTS", ".")).resolve() != HERE:
        return ["run this through scripts/coord/premerge.sh"]
    batch = gh(f"pulls/{number}")
    head = batch["head"]["sha"]
    if not is_batch(batch) or batch["state"] != "open" or batch["base"]["ref"] != BASE:
        return [f"#{number} is not an open batch PR against {BASE}"]
    if os.environ.get("PREMERGE_EXPECT_HEAD", head) != head:
        return [f"the head moved to {head} during the check"]
    git("fetch", "-q", REMOTE, head)

    print("== batch members")
    holds = git("merge-base", "--is-ancestor", master, head, check=False)
    # First: it completes a shallow clone's history, which read_history reads too.
    why = holds.returncode and not_tested_as_landed(master, head)
    members, problems = read_history(head, master)
    if why:
        problems.append(
            f"it does not hold current {BASE} {why}: merge {BASE} into the batch and "
            "let the full run finish"
        )
    elif holds.returncode:
        print(
            f"  {head} does not hold {BASE} {master}, but its content is the same "
            "and was tested"
        )
    problems += left_out(members, master, batch.get("body") or "", head)
    problems += unreviewed_gate_files(members, head, master)
    numbers = {pr["number"] for pr in members}
    waivers, wrong = read_waivers(os.environ.get("PREMERGE_WAIVE", ""), numbers)
    problems += wrong
    allowed_forks = os.environ.get("PREMERGE_ALLOW_FORK", "").split()
    for pr in members:
        n = pr["number"]
        print(f"\n== member #{n}")
        if pr.get("draft"):
            problems.append(f"#{n} is a draft")
        if not in_repo(pr):
            if str(n) not in allowed_forks:
                problems.append(
                    f"#{n} is from a fork (PREMERGE_ALLOW_FORK={n} accepts it)"
                )
            else:
                print("  from a fork: accepted by PREMERGE_ALLOW_FORK")
        if not reviewed(pr, waivers.get(n, ""), head):
            problems.append(f"#{n} is not fully reviewed")

    print("\n== full test run")
    problems += ci_problems(
        gh_pages(f"actions/runs?head_sha={head}", "workflow_runs"),
        lambda run: gh_pages(f"actions/runs/{run}/jobs?filter=latest", "jobs"),
        batch["head"]["ref"],
    )
    return problems


def main(argv):
    if len(argv) == 2 and argv[0] == "--kind" and argv[1].isdecimal():
        print("batch" if is_batch(gh(f"pulls/{argv[1]}")) else "member")
        return 0
    if len(argv) != 1 or not argv[0].isdecimal():
        sys.exit(__doc__)
    problems = check(argv[0])
    for problem in problems:
        print(f"BLOCKS: {printable(problem)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
