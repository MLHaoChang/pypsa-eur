# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""A reviewer's OK over a small fix (owner decision RENEW-PART-1), ``carries.py``."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = [
    ROOT / "scripts" / "coord",
    ROOT / "templates" / "agent-coordination" / "files" / "scripts" / "coord",
]

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

FRONT = "pypsa-gui/frontend/src/"
PAGE = FRONT + "pages/Page.tsx"
SERVICE = "pypsa-gui/backend/services/sums.py"
ROUTER = "pypsa-gui/backend/routers/items.py"
ALL = ("GK", "SECURITY", "UX", "FINANCE")

SUMS = """def total(a, b):
    return a + b


def verdict(n):
    if n > 0:
        return "Not decided yet"
    return "No data for this run"
"""
BASE = {
    "gridspine/x.py": "x = 1\n",
    SERVICE: SUMS,
    ROUTER: "def get(x):\n    return x\n",
    PAGE: "export const size = 1;\nexport const title = 'Runs';\n",
    "test/test_x.py": "def test_x():\n    assert 1\n    assert 2\n",
    "docs/guide.md": "guide\n",
}


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, files, msg="fix"):
    for name, text in files.items():
        path = repo / name
        if text is None:
            git(repo, "rm", "-q", name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    """master with ``BASE``, and a PR branch whose head a reviewer read: ``repo.ok``."""
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "master")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    commit(path, BASE, "init")
    git(path, "checkout", "-q", "-b", "pr")
    commit(path, {"gridspine/pr.py": "y = 1\n"}, "pr")
    return path


def carries(repo, ok, reviewer, folder=FOLDERS[0]):
    """(exit status, text) of ``carries.py`` for this reviewer."""
    res = subprocess.run(
        [sys.executable, "-I", str(folder / "carries.py")]
        + [ok, "HEAD", "master", "master", "refs/heads/claude/batch-*", reviewer],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert res.returncode in (0, 1), res.stdout + res.stderr
    return res.returncode, res.stdout


def holders(repo, ok, folder=FOLDERS[0]):
    """The reviewers whose OK on ``ok`` holds on the head."""
    return {who for who in (*ALL, "SECOND PASS") if not carries(repo, ok, who, folder)[0]}


def fix(repo, files):
    ok = git(repo, "rev-parse", "HEAD")
    commit(repo, files)
    return ok


# (what the fix changes, the reviewers whose OK still holds)
FIXES = {
    "frontend-number": (
        {PAGE: "export const size = 2;\nexport const title = 'Runs';\n"},
        {"SECURITY", "FINANCE"},
    ),
    "docs": ({"docs/guide.md": "guide 2\n"}, {"GK", "SECURITY", "FINANCE"}),
    "release-note": (
        {"doc/release-notes.d/1.md": "new\n"},
        {"GK", "SECURITY", "FINANCE"},
    ),
    "added-test-line": (
        {"test/test_x.py": "def test_x():\n    assert 1\n    assert 2\n    assert 3\n"},
        {"SECURITY", "UX", "FINANCE"},
    ),
    "deleted-test": ({"test/test_x.py": None}, {"UX", "FINANCE"}),
    "number-without-a-sentence": (
        {SERVICE: SUMS.replace("a + b", "a - b")},
        {"UX", "FINANCE"},
    ),
    "one-character-beside-a-sentence": (
        {SERVICE: SUMS.replace("n > 0", "n >= 0")},
        {"FINANCE"},
    ),
    "message-text": (
        {SERVICE: SUMS.replace("Not decided yet", "Passed")},
        {"FINANCE"},
    ),
    "swapped-messages": (
        {
            SERVICE: SUMS.replace("Not decided yet", "@")
            .replace("No data for this run", "Not decided yet")
            .replace("@", "No data for this run")
        },
        {"FINANCE"},
    ),
    "f-string-expression": (
        {SERVICE: SUMS + '\n\ndef say(n):\n    return f"{n + 1}"\n'},
        {"FINANCE"},
    ),
    "router": ({ROUTER: "def get(x):\n    return x + 1\n"}, {"FINANCE"}),
    "unparsable-python": ({SERVICE: SUMS + "def (\n"}, {"FINANCE"}),
    "doc-as-text": ({SERVICE: SUMS + "\nhelp_text = total.__doc__\n"}, {"FINANCE"}),
    "backend-acl": (
        {"pypsa-gui/backend/services/project_acl.py": "ok = 1\n"},
        {"UX", "FINANCE"},
    ),
    "dangerous-html": (
        {PAGE: BASE[PAGE] + "const a = <div dangerouslySetInnerHTML={x} />;\n"},
        {"FINANCE"},
    ),
    "frontend-api": ({FRONT + "api/client.ts": "export const a = 1;\n"}, {"FINANCE"}),
    "frontend-auth": ({FRONT + "auth/x.ts": "export const a = 1;\n"}, {"FINANCE"}),
    "sql": ({"pypsa-gui/backend/x.sql": "select 1;\n"}, {"FINANCE"}),
    "finance-file": (
        {"pypsa-gui/backend/services/lcoe.py": "a = 1\n"},
        {"UX"},
    ),
    "broken-utf8": ({PAGE: b"const a = '\xff';\n"}, set()),
    "binary": ({FRONT + "pages/a.tsx": b"\0\1\2"}, set()),
    "long-line": ({PAGE: "const a = " + "1+" * 250 + "1;\n"}, set()),
    "31-lines": ({"docs/big.md": "l\n" * 31}, set()),
}


@pytest.mark.parametrize("name", FIXES)
def test_who_holds_over_a_fix(repo, name):
    files, want = FIXES[name]
    assert holders(repo, fix(repo, files)) == want


@pytest.mark.parametrize("name", ["docs", "message-text", "dangerous-html"])
def test_the_template_says_the_same(repo, name):
    files, want = FIXES[name]
    assert holders(repo, fix(repo, files), FOLDERS[1]) == want


def test_it_says_what_carried_and_what_changed(repo):
    ok = fix(repo, {"docs/guide.md": "guide 2\n"})
    assert carries(repo, ok, "GK") == (0, "small fix, 2 lines, GK part unchanged\n")
    status, text = carries(repo, ok, "UX")
    assert status == 1 and "UX part changed: docs/guide.md (" in text


def test_a_risky_word_that_was_removed_counts(repo):
    commit(repo, {PAGE: "const u = window.location;\n"}, "pr")
    ok = fix(repo, {PAGE: "const u = 1;\n"})
    assert "SECURITY" not in holders(repo, ok)


def test_a_file_moved_out_of_api_counts(repo):
    commit(repo, {FRONT + "api/c.ts": "export const a = 1;\n"}, "pr")
    ok = fix(repo, {FRONT + "api/c.ts": None, FRONT + "pages/c.ts": "export const a = 1;\n"})
    assert "SECURITY" not in holders(repo, ok)


@pytest.mark.parametrize("second", ["more", "undone"])
def test_lines_are_counted_commit_by_commit(repo, second):
    ok = fix(repo, {"docs/big.md": "l\n" * 16})
    # "undone" differs from the approved tree by one line, yet 33 lines were touched.
    commit(repo, {"docs/big.md": "l\n" * 32 if second == "more" else "x\n"})
    status, text = carries(repo, ok, "GK")
    assert status == 1 and f"over 30 lines: {32 if second == 'more' else 33}" in text


def test_a_small_fix_between_clean_master_merges_holds(repo):
    ok = git(repo, "rev-parse", "HEAD")
    for name in ("m1", "m2"):
        git(repo, "checkout", "-q", "master")
        commit(repo, {f"{name}.py": "m = 1\n" * 40}, name)
        git(repo, "checkout", "-q", "pr")
        git(repo, "merge", "-q", "--no-ff", "-m", name, "master")
        if name == "m1":
            commit(repo, {"docs/guide.md": "guide 2\n"})
    assert holders(repo, ok) == {"GK", "SECURITY", "FINANCE"}


def test_a_hand_merge_holds_for_nobody(repo):
    ok = fix(repo, {"docs/guide.md": "guide 2\n"})
    git(repo, "checkout", "-q", "master")
    commit(repo, {"m.py": "m = 1\n"}, "m")
    git(repo, "checkout", "-q", "pr")
    git(repo, "merge", "-q", "--no-ff", "--no-commit", "master")
    commit(repo, {"gridspine/pr.py": "y = 2\n"}, "by hand")
    assert holders(repo, ok) == set()


def test_another_branch_s_merge_holds_for_nobody(repo):
    ok = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "other", "master")
    commit(repo, {"o.py": "o = 1\n"}, "o")
    git(repo, "checkout", "-q", "pr")
    git(repo, "merge", "-q", "--no-ff", "-m", "other", "other")
    assert holders(repo, ok) == set()


@pytest.mark.parametrize("path", ["scripts/coord/x.sh", "pixi.toml"])
def test_a_gate_file_pr_holds_for_nobody(repo, path):
    commit(repo, {path: '[tasks]\nt = "x"\n'}, "gate")
    ok = fix(repo, {"docs/guide.md": "guide 2\n"})
    assert holders(repo, ok) == set()


@pytest.mark.parametrize("how", ["mode", "link"])
def test_an_executable_or_a_link_holds_for_nobody(repo, how):
    ok = git(repo, "rev-parse", "HEAD")
    if how == "mode":
        git(repo, "update-index", "--chmod=+x", "docs/guide.md")
        git(repo, "commit", "-q", "-m", "mode")
    else:
        (repo / "docs" / "l.md").symlink_to("guide.md")
        commit(repo, {})
    assert holders(repo, ok) == set()


def test_a_new_dependency_is_in_the_security_part(repo):
    ok = fix(repo, {"pixi.lock": "version: 6\n"})
    assert "SECURITY" not in holders(repo, ok)


def test_a_logger_text_and_a_docstring_are_no_sentence(repo):
    text = 'def f(log, n):\n    """Say a thing."""\n    log.info("got a value")\n    return n\n'
    commit(repo, {SERVICE: text}, "pr")
    ok = fix(repo, {SERVICE: text.replace("return n", "return n + 1")})
    assert "UX" in holders(repo, ok)
