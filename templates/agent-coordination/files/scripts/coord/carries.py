# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Does a reviewer's OK on an older commit still hold on the head?

    python3 scripts/coord/carries.py OK_SHA HEAD BASE [BASE_NAME [BATCH_REF_PATTERN [REVIEWER]]]

The one copy of the rule (owner decisions APPROVAL-CARRY-1, OK-FRESH-1):
``premerge.sh`` runs it and ``gates.py`` imports it. After the OK only these may
come: merges without hand work of the base branch or of a merge lead's batch,
and commits that touch only notes and screenshots under ``.scratch/``. A PR that
changes gate files (GATE-FILES-1, ``gate_files.py``) carries over base-branch merges
alone, and premerge.sh asks for its GK and SECURITY OK on the exact head.

With a REVIEWER, an OK also carries over a small fix that leaves that reviewer's part
alone (owner decision RENEW-PART-1). Only GK, SECURITY, UX and FINANCE have a part:
SECOND PASS never carries over code. Never on a PR that changes a gate file, over a merge
the rule above refuses, or over a symlink, executable, submodule, binary or unreadable
file. A small fix is at most SMALL_LINES added plus removed lines, summed commit by commit
since the commit the reviewer named (added test lines and .scratch/ notes not counted), none
over LINE_CHARS characters. The parts are in ``part_hit``; an unclear case is a hit.

A merged batch may hold work nobody approved, and any session can push a batch
branch. So a head that merged a batch waits until that batch is on the base
branch, whatever the OKs say (``batch_waits``); a carried OK over a merged commit
that no batch branch holds any more is stale.

    python3 scripts/coord/carries.py --waits HEAD BASE BASE_NAME BATCH_REF_PATTERN

prints one line per thing that blocks the head, and nothing when nothing does.

Exit 0 prints what carried; exit 1 prints the commits to review; any other exit
means git could not answer, which is no carry.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))  # also under python3 -I
GATE_FILES = Path(__file__).resolve().parent / "gate_files.py"
NOTE = re.compile(r"\.scratch/.+\.(md|png|jpg|jpeg|webp)", re.DOTALL)
BATCH_NAME = re.compile(r"claude/batch-[\w./-]*\w")
# Every entry, whatever .gitmodules says, and a rename under both names.
DIFF = ("diff-tree", "-r", "-z", "--no-renames", "--ignore-submodules=none")
PLAIN_FILE = {"100644", "000000"}  # no symlink, submodule or executable
SMALL_LINES, LINE_CHARS = 30, 400
PARTS = ("GK", "SECURITY", "UX", "FINANCE")
FRONTEND = "pypsa-gui/frontend/"
# Screens a SECURITY OK may carry over, when they hold none of the words below.
FRONTEND_HARMLESS = re.compile(r"pypsa-gui/frontend/src/(?!api/|auth/).*\.(tsx?|css)", re.DOTALL)
RISKY = re.compile(
    r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|srcDoc|iframe"
    r"|<object\b|<embed\b|rehype|href|src=|url\(|@import|window\.location"
    r"|location\.(href|assign|replace)|window\.open|createObjectURL|fetch|axios"
    r"|XMLHttpRequest|EventSource|WebSocket|sendBeacon|serviceWorker|localStorage"
    r"|sessionStorage|indexedDB|document\.cookie|postMessage|eval|new Function|import\("
    r"|permission|role|owner|member|token|password|session|sanitiz|escape|quote",
    re.IGNORECASE,
)
MONEY = re.compile(
    r"finance|cost|price|econom|tariff|invest|capex|lcoe|budget|commercial|money",
    re.IGNORECASE,
)
LOGGERS = {"log", "logger", "logging", "_log", "_logger", "LOG", "LOGGER"}
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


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


def blob(cwd, commit, path):
    """The file's text at ``commit``, "" when it is not there; strictly UTF-8."""
    if not git(cwd, "ls-tree", "--full-tree", commit, "--", f":(literal){path}"):
        return ""
    done = subprocess.run(
        ["git", "cat-file", "blob", f"{commit}:{path}"], cwd=cwd, capture_output=True
    )
    if done.returncode:
        raise RuntimeError(f"git cat-file: {path}")
    return done.stdout.decode("utf-8")


def changed_lines(cwd, old, new, path):
    """([old line numbers removed], [new line numbers added], [their texts, both])."""
    out = git(
        cwd,
        "diff",
        "--no-renames",
        "--no-ext-diff",
        "--no-textconv",
        "--text",
        "-U0",
        old,
        new,
        "--",
        f":(literal){path}",
    )
    removed, added, texts, inside = [], [], [], False
    for line in out.split("\n"):
        if hunk := HUNK.match(line):
            a, n, b, m = (1 if g is None else int(g) for g in hunk.groups())
            removed += range(a, a + n)
            added += range(b, b + m)
            inside = True
        elif inside and line[:1] in ("+", "-"):
            texts.append(line[1:])
    return removed, added, texts


class Strings(ast.NodeVisitor):
    """The string constants in source order, f-strings whole, without docstrings."""

    def __init__(self):
        self.found = []  # (what is compared, a sentence a user may read, node)
        self.logging = 0

    def body(self, node):
        first = node.body[0] if node.body else None
        for child in ast.iter_child_nodes(node):
            docstring = (
                child is first
                and isinstance(child, ast.Expr)
                and isinstance(child.value, ast.Constant)
                and isinstance(child.value.value, str)
            )
            if not docstring:
                self.visit(child)

    visit_Module = visit_ClassDef = visit_FunctionDef = body
    visit_AsyncFunctionDef = body

    def visit_Call(self, node):
        root = node.func
        while isinstance(root, ast.Attribute):
            if root.attr in LOGGERS:
                break
            root = root.value
        name = getattr(root, "attr", getattr(root, "id", None))
        quiet = isinstance(node.func, ast.Attribute) and name in LOGGERS
        self.logging += quiet
        self.generic_visit(node)
        self.logging -= quiet

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            self.found.append((node.value, " " in node.value and not self.logging, node))

    def visit_JoinedStr(self, node):
        parts = (v.value for v in node.values if isinstance(v, ast.Constant))
        sentence = any(" " in p for p in parts) and not self.logging
        self.found.append((ast.dump(node), sentence, node))


def parsed(source):
    """(tree, its strings, the lines a sentence is on)."""
    tree = ast.parse(source)
    strings = Strings()
    strings.visit(tree)
    spoken = [n.lineno for _, sentence, n in strings.found if sentence]
    for node in ast.walk(tree):
        if "__doc__" in (getattr(node, "id", None), getattr(node, "attr", None)):
            raise ValueError("uses __doc__ as text")
    return tree, [text for text, _, _ in strings.found], spoken


def span(node):
    first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
    return range(first, node.end_lineno + 1)


def beside_a_sentence(tree, spoken, lines):
    """The first changed line in a function, or module statement, that has a sentence."""
    functions, statements, todo = [], [], list(tree.body)
    while todo:
        node = todo.pop()
        if isinstance(node, ast.ClassDef):
            todo += node.body
        else:
            statements.append(span(node))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(span(node))
    for line in lines:
        units = [s for s in functions if line in s] or [s for s in statements if line in s]
        if any(said in unit for unit in units for said in spoken):
            return line
    return None


def part_hit(reviewer, path, before, after, removed, added):
    """Why this change of one file is in the reviewer's part, or None."""
    from gate_files import LOCK, is_code, is_test

    note = not is_code(path) and not is_test(path)
    if reviewer == "GK":
        return None if note else "code or a test"
    if reviewer == "FINANCE":
        return "money code" if MONEY.search(path) else None
    if reviewer == "SECURITY":
        if note or is_test(path) and path != LOCK and after:
            return None
        if not FRONTEND_HARMLESS.fullmatch(path) or is_test(path):
            return "not a file a SECURITY OK carries over"
        word = RISKY.search(before) or RISKY.search(after)
        return f"holds {word[0]!r}" if word else None
    if path.startswith(".scratch/") or is_test(path) and path != LOCK:
        return None
    if "routers/" in path:
        return "a router"
    if path.startswith(FRONTEND) or not path.endswith(".py"):
        return "a file users may read"
    try:
        old_tree, old_strings, old_spoken = parsed(before)
        new_tree, new_strings, new_spoken = parsed(after)
    except Exception as exc:  # whatever the parser says, the reviewer looks
        return f"not parsed: {type(exc).__name__} {exc}"[:80]
    if old_strings != new_strings:
        return "its strings differ"
    line = beside_a_sentence(new_tree, new_spoken, added) or beside_a_sentence(
        old_tree, old_spoken, removed
    )
    return f"line {line} is beside a sentence users read" if line else None


def small_fix(cwd, reviewer, commits):
    """(True, what carried) or (False, why not) for the fix ``commits``."""
    from gate_files import LOCK, is_test

    total, hit = 0, None
    for parent, commit in commits:
        fields = git(cwd, *DIFF, parent, commit).split("\0")[:-1]
        for meta, path in zip(fields[::2], fields[1::2]):
            old_mode, new_mode = meta.split()[0].lstrip(":"), meta.split()[1]
            name = path if path.isprintable() else repr(path)
            if not {old_mode, new_mode} <= PLAIN_FILE:
                return False, f"{name}: a link, executable or submodule"
            if NOTE.fullmatch(path):
                continue
            try:
                before, after = blob(cwd, parent, path), blob(cwd, commit, path)
            except UnicodeDecodeError:
                return False, f"{name}: not readable as UTF-8 text"
            if "\0" in before or "\0" in after:
                return False, f"{name}: binary"
            removed, added, texts = changed_lines(cwd, parent, commit, path)
            if any(len(t) > LINE_CHARS for t in texts):
                return False, f"{name}: a line over {LINE_CHARS} characters"
            total += len(removed) + (0 if is_test(path) and path != LOCK else len(added))
            why = part_hit(reviewer, path, before, after, removed, added)
            hit = hit or (why and f"{reviewer} part changed: {name} ({why})")
    if total > SMALL_LINES:
        return False, f"over {SMALL_LINES} lines: {total}"
    if hit:
        return False, hit
    return True, f"small fix, {total} lines, {reviewer} part unchanged"


def carries(
    ok, head, base, base_name="master", batches=None, cwd=None, reviewer=None
):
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
    fixes, hard = [], False  # for the small-fix rule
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
        if len(parents) == 1 and parents[0] == previous:
            if not (kind and not why):
                fixes.append((previous, commit))
        elif why or not kind:
            hard = True
        previous = commit
    if not broke:
        return True, ", ".join(kinds)
    # Equal content alone: a lost batch commit is stale all the same.
    tree, _, clean = merge_tree(cwd, ok, base)
    own = git(cwd, "rev-parse", f"{head}^{{tree}}").strip()
    if clean and not unheld and tree == own:
        return True, f"same tree as the approved commit merged with {base_name}"
    if reviewer in PARTS and fixes and not hard and not gate and not unheld:
        held, text = small_fix(cwd, reviewer, fixes)
        if held:
            return True, ", ".join([text, *kinds])
        broke.append(text)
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
        reviewer = argv[5] if len(argv) > 5 else None
        held, text = carries(ok, head, base, name, batches, reviewer=reviewer)
    except (RuntimeError, OSError) as exc:
        print(f"not decided: {exc}")
        return 2
    print(text)
    return 0 if held else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
