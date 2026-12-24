# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Does a reviewer's OK on an older commit still hold on the head?

    python3 scripts/coord/carries.py OK_SHA HEAD BASE [BATCH_REF_PATTERN]

The one copy of the rule (owner decisions APPROVAL-CARRY-1, OK-FRESH-1):
``premerge.sh`` runs it and ``gates.py`` imports it. After the OK only these may
come: merges without hand work of the base branch or of a merge lead's batch,
and commits that touch only notes and screenshots under ``.scratch/``. A PR that
changes gate files (GATE-FILES-1) carries over base-branch merges alone.

A merged batch may hold work nobody approved, and any session can push a batch
branch. So while a merged batch commit is not on the base branch the OK carries
but the landing waits; once no batch branch holds it either, the OK is stale.

Exit 0 prints what carried; exit 3 the same and then one "waits for batch ...
to land" line each; exit 1 prints the commits to review; any other exit means git
could not answer, which is no carry.
"""

import re
import subprocess
import sys

GATE = re.compile(
    r"^(templates/agent-coordination/files/)?"
    r"((\.|dot-)github/(workflows|scripts)/|scripts/coord/|(\.|dot-)claude/(hooks/|settings\.json$))"
)
NOTE = re.compile(r"\.scratch/.+\.(md|png|jpg|jpeg|webp)", re.DOTALL)
PLAIN_FILE = {"100644", "000000"}  # no symlink, submodule or executable


def git(cwd, *args, ok=(0,)):
    done = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace"
    )
    if done.returncode not in ok:
        raise RuntimeError(f"git {args[0]}: {done.stderr.strip()[:200]}")
    return done.stdout


def changed(cwd, a, b):
    """Paths that differ; a rename counts under both its names."""
    out = git(cwd, "diff-tree", "-r", "-z", "--no-renames", "--name-only", a, b)
    return [p for p in out.split("\0") if p]


def only_notes(cwd, parent, commit):
    fields = git(cwd, "diff-tree", "-r", "-z", "--no-renames", parent, commit)
    fields = fields.split("\0")[:-1]
    for meta, path in zip(fields[::2], fields[1::2]):
        modes = {meta.split()[0].lstrip(":"), meta.split()[1]}
        if not (modes <= PLAIN_FILE and NOTE.fullmatch(path)):
            return False
    return True


def merge_tree(cwd, a, b):
    """(tree of the automatic merge, conflicted paths)."""
    out = git(cwd, "merge-tree", "--write-tree", "--name-only", a, b, ok=(0, 1))
    lines = out.split("\n")
    end = lines.index("", 1) if "" in lines[1:] else len(lines)
    return lines[0], lines[1:end]


def is_ancestor(cwd, a, b):
    done = subprocess.run(
        ["git", "merge-base", "--is-ancestor", a, b], cwd=cwd, capture_output=True
    )
    if done.returncode not in (0, 1):
        raise RuntimeError(
            f"git merge-base: {done.stderr.decode(errors='replace')[:200]}"
        )
    return done.returncode == 0


def batch_holding(cwd, commit, head, patterns):
    """The batch branch that contains ``commit``; the PR's own branch is none."""
    if not patterns:
        return None
    refs = git(
        cwd,
        "for-each-ref",
        f"--contains={commit}",
        "--format=%(objectname) %(refname)",
        patterns,
    )
    held = [line.split(" ", 1) for line in refs.splitlines()]
    held = [(tip != commit, ref) for tip, ref in held if tip != head]
    if not held:
        return None
    ref = min(held)[1]  # the branch whose tip was merged names it best
    return ref[ref.index("claude/") :]


def carries(ok, head, base, base_name="master", batches=None, cwd=None):
    """(held, what carried or what to review, "waits for batch ..." lines)."""
    ok = git(cwd, "rev-parse", "--verify", f"{ok}^{{commit}}").strip()
    head = git(cwd, "rev-parse", "--verify", f"{head}^{{commit}}").strip()
    if not is_ancestor(cwd, ok, head):
        gone = "the approved commit is not in the head's history: read it all"
        return False, gone, []
    since = git(cwd, "merge-base", base, head).strip()
    gate = any(GATE.match(p) for p in changed(cwd, since, head))
    kinds, broke, previous = [], [], ok
    waits, unheld = [], False  # merged commits not on the base branch
    walk = git(
        cwd, "rev-list", "--first-parent", "--reverse", "--parents", f"{ok}..{head}"
    )
    for row in walk.splitlines():
        commit, *parents = row.split()
        why, kind, batch = [], None, None
        for side in parents[1:]:
            if is_ancestor(cwd, side, base):
                continue
            if batch := batch_holding(cwd, side, head, batches):
                line = f"waits for batch {batch} to land"
                if line not in waits:
                    waits.append(line)
            else:
                unheld = True
        if not parents or parents[0] != previous:
            why.append("its first parent is not the version before it")
        elif len(parents) == 2:
            first, second = parents
            tree, conflicts = merge_tree(cwd, first, second)
            own = git(cwd, "rev-parse", f"{commit}^{{tree}}").strip()
            if conflicts or tree != own:
                hand = sorted({*conflicts, *changed(cwd, tree, own)})
                why.append("hand-merged: " + " ".join(hand))
            if is_ancestor(cwd, second, base):
                kind = f"clean {base_name} merge"
            elif batch:
                kind = f"clean merge of batch {batch}"
                if gate:
                    why.append("batch merge on a gate-file PR, which needs this head")
            else:
                why.append(f"merges neither {base_name} nor a batch")
        elif len(parents) == 1 and only_notes(cwd, parents[0], commit):
            kind = "notes under .scratch/"
            if gate:
                why.append("notes on a gate-file PR, which needs this head")
        elif len(parents) > 2:
            why.append("merge of more than two parents")
        if why or not kind:
            line = git(cwd, "log", "-1", "--format=%h %s", commit).strip()
            broke.append(line + (f" ({'; '.join(why)})" if why else ""))
        elif kind not in kinds:
            kinds.append(kind)
        previous = commit
    if not broke:
        return True, ", ".join(kinds), waits
    # Equal content alone: a merged batch still has to land, a lost one is stale.
    tree, conflicts = merge_tree(cwd, ok, base)
    own = git(cwd, "rev-parse", f"{head}^{{tree}}").strip()
    if not (unheld or conflicts) and tree == own:
        same = f"same tree as the approved commit merged with {base_name}"
        return True, same, waits
    return False, "\n".join(broke), []


def main(argv):
    ok, head, base = argv[:3]
    name = argv[3] if len(argv) > 3 else "master"
    batches = argv[4] if len(argv) > 4 else None
    try:
        held, text, waits = carries(ok, head, base, name, batches)
    except (RuntimeError, OSError) as exc:
        print(f"not decided: {exc}")
        return 2
    print("\n".join([text, *waits]))
    if not held:
        return 1
    return 3 if waits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
