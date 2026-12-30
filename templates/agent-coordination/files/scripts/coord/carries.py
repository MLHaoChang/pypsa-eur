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
changes gate files (GATE-FILES-1, ``gate_files.py``) carries over base-branch merges
alone, and premerge.sh asks for its GK and SECURITY OK on the exact head.

A merged batch may hold work nobody approved, and any session can push a batch
branch. So a head that merged a batch waits until that batch is on the base
branch, whatever the OKs say (``batch_waits``); a carried OK over a merged commit
that no batch branch holds any more is stale.

    python3 scripts/coord/carries.py --waits HEAD BASE BASE_NAME BATCH_REF_PATTERN

prints one line per thing that blocks the head, and nothing when nothing does.

Exit 0 prints what carried; exit 1 prints the commits to review; any other exit
means git could not answer, which is no carry.
"""

import re
import subprocess
import sys
from pathlib import Path

GATE_FILES = Path(__file__).resolve().parent / "gate_files.py"
NOTE = re.compile(r"\.scratch/.+\.(md|png|jpg|jpeg|webp)", re.DOTALL)
BATCH_NAME = re.compile(r"claude/batch-[\w./-]*\w")
# Every entry, whatever .gitmodules says, and a rename under both names.
DIFF = ("diff-tree", "-r", "-z", "--no-renames", "--ignore-submodules=none")
PLAIN_FILE = {"100644", "000000"}  # no symlink, submodule or executable


def git(cwd, *args):
    done = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace"
    )
    if done.returncode:
        raise RuntimeError(f"git {args[0]}: {done.stderr.strip()[:200]}")
    return done.stdout


def changed(cwd, a, b):
    """Paths that differ; a rename counts under both its names."""
    out = git(cwd, *DIFF, "--name-only", a, b)
    return [p for p in out.split("\0") if p]


def only_notes(cwd, parent, commit):
    fields = git(cwd, *DIFF, parent, commit)
    fields = fields.split("\0")[:-1]
    for meta, path in zip(fields[::2], fields[1::2]):
        modes = {meta.split()[0].lstrip(":"), meta.split()[1]}
        if not (modes <= PLAIN_FILE and NOTE.fullmatch(path)):
            return False
    return True


def merge_tree(cwd, a, b):
    """
    (tree of the automatic merge, conflicted paths, whether git found none).

    The exit status decides: a "directory rename split" conflict lists no path.
    """
    done = subprocess.run(
        ["git", "merge-tree", "--write-tree", "--name-only", a, b],
        cwd=cwd,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if done.returncode not in (0, 1):
        raise RuntimeError(f"git merge-tree: {done.stderr.strip()[:200]}")
    lines = done.stdout.split("\n")
    end = lines.index("", 1) if "" in lines[1:] else len(lines)
    return lines[0], lines[1:end], done.returncode == 0


def changes_a_gate_file(cwd, old, new):
    done = subprocess.run(
        [sys.executable, "-I", str(GATE_FILES), old, new],
        cwd=cwd,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if done.returncode:
        raise RuntimeError(f"gate_files.py: {done.stderr.strip()[-200:]}")
    return any(line.startswith("GATE\t") for line in done.stdout.splitlines())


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
    """A batch branch with ``commit`` and without ``head``: one with the PR is none."""
    if not patterns:
        return None
    refs = git(
        cwd,
        "for-each-ref",
        f"--contains={commit}",
        f"--no-contains={head}",
        "--format=%(objectname) %(refname)",
        patterns,
    )
    held = [line.split(" ", 1) for line in refs.splitlines()]
    if not held:
        return None
    # The branch whose tip was merged names it best.
    ref = min((tip != commit, ref) for tip, ref in held)[1]
    return ref[ref.index("claude/") :]


def batch_waits(head, base, base_name="master", batches=None, cwd=None):
    """
    Lines that block ``head`` for what it merged, whatever the OKs say.

    The merge's message can only add a line: it says which batch a lost commit
    came from.
    """
    lines = []
    walk = git(cwd, "rev-list", "--merges", "--parents", f"{base}..{head}")
    for row in walk.splitlines():
        commit, _, *sides = row.split()
        for side in sides:
            if is_ancestor(cwd, side, base):
                continue
            if batch := batch_holding(cwd, side, head, batches):
                line = f"waits for batch {batch} to land"
            elif named := BATCH_NAME.search(
                git(cwd, "log", "-1", "--format=%B", commit)
            ):
                line = (
                    f"check merge {commit[:9]}: it names {named[0]}, and what it "
                    f"merged is neither on {base_name} nor in a batch without this PR"
                )
            else:
                continue
            if line not in lines:
                lines.append(line)
    return lines


def carries(ok, head, base, base_name="master", batches=None, cwd=None):
    """(True, what carried) or (False, what to review)."""
    ok = git(cwd, "rev-parse", "--verify", f"{ok}^{{commit}}").strip()
    head = git(cwd, "rev-parse", "--verify", f"{head}^{{commit}}").strip()
    if not is_ancestor(cwd, ok, head):
        gone = "the approved commit is not in the head's history: read it all"
        return False, gone
    # From the merge base on purpose, not as premerge.sh compares: it is stricter.
    since = git(cwd, "merge-base", base, head).strip()
    gate = changes_a_gate_file(cwd, since, head)
    kinds, broke, previous = [], [], ok
    unheld = False  # a merged commit on neither the base branch nor a batch
    walk = git(
        cwd, "rev-list", "--first-parent", "--reverse", "--parents", f"{ok}..{head}"
    )
    for row in walk.splitlines():
        commit, *parents = row.split()
        why, kind = [], None
        for side in parents[1:]:
            if not is_ancestor(cwd, side, base):
                unheld = unheld or not batch_holding(cwd, side, head, batches)
        if not parents or parents[0] != previous:
            why.append("its first parent is not the version before it")
        elif len(parents) == 2:
            first, second = parents
            tree, conflicts, clean = merge_tree(cwd, first, second)
            own = git(cwd, "rev-parse", f"{commit}^{{tree}}").strip()
            if not clean or tree != own:
                hand = sorted({*conflicts, *changed(cwd, tree, own)})
                why.append("hand-merged: " + " ".join(hand))
            if is_ancestor(cwd, second, base):
                kind = f"clean {base_name} merge"
            elif batch := batch_holding(cwd, second, head, batches):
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
        return True, ", ".join(kinds)
    # Equal content alone: a lost batch commit is stale all the same.
    tree, _, clean = merge_tree(cwd, ok, base)
    own = git(cwd, "rev-parse", f"{head}^{{tree}}").strip()
    if clean and not unheld and tree == own:
        return True, f"same tree as the approved commit merged with {base_name}"
    return False, "\n".join(broke)


def main(argv):
    waits = argv[:1] == ["--waits"]
    if waits:
        argv = argv[1:]
    try:
        if waits:
            head, base, name, batches = argv
            for line in batch_waits(head, base, name, batches):
                print(line)
            return 0
        ok, head, base = argv[:3]
        name = argv[3] if len(argv) > 3 else "master"
        batches = argv[4] if len(argv) > 4 else None
        held, text = carries(ok, head, base, name, batches)
    except (RuntimeError, OSError) as exc:
        print(f"not decided: {exc}")
        return 2
    print(text)
    return 0 if held else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
