# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""A batch that was closed without a merge: ``scripts/coord/carries.py``."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/coord"))
import carries  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

REPO = "MLHaoChang/pypsa-eur"
PATTERN = "refs/heads/claude/batch-*"

# Answers only the one question asked, in the one way it may be asked.
FAKE_GH = f"""#!{sys.executable} -I
import json, sys, time
from pathlib import Path
data = json.loads((Path(__file__).parent / "answers.json").read_text())
args = sys.argv[1:]
want = ["api", "-X", "GET", "repos/{REPO}/pulls", "-f", "state=all", "-f"]
if args[:7] != want or args[8:] != ["-f", "per_page=100"]:
    sys.exit(f"unexpected: {{args}}")
with (Path(__file__).parent / "asked").open("a") as log:
    log.write(args[7] + "\\n")
if data.get("mode") == "fail":
    sys.exit(1)
if data.get("mode") == "hang":
    time.sleep(30)
if data.get("mode") == "garbage":
    sys.exit(print("<html>"))
print(json.dumps(data["prs"].get(args[7].removeprefix("head=MLHaoChang:"), [])))
"""


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class Repo:
    def __init__(self, tmp_path, monkeypatch):
        self.path, self.bin = tmp_path / "repo", tmp_path / "bin"
        self.path.mkdir()
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH)
        (self.bin / "gh").chmod(0o755)
        monkeypatch.setenv("PATH", f"{self.bin}:{os.environ['PATH']}")
        carries.closed.cache_clear()
        self.answers = {"prs": {}}
        git(self.path, "init", "-q", "-b", "master")
        git(self.path, "config", "user.email", "t@example.com")
        git(self.path, "config", "user.name", "t")
        self.commit("a.py")
        self.say()

    def say(self, **answers):
        self.answers |= answers
        (self.bin / "answers.json").write_text(json.dumps(self.answers))
        carries.closed.cache_clear()

    def commit(self, name):
        (self.path / name).write_text(name)
        git(self.path, "add", "-A")
        git(self.path, "commit", "-q", "-m", name)
        return git(self.path, "rev-parse", "HEAD")

    def branch(self, name, start="master"):
        git(self.path, "checkout", "-q", "-B", name, start)

    def merge(self, ref, msg="merge"):
        git(self.path, "merge", "-q", "--no-ff", "-m", msg, ref)
        return git(self.path, "rev-parse", "HEAD")

    def pr(self, branch, state="closed", merged=None, sha=None, repo=REPO, ref=None):
        """Add a PR from ``branch`` to what GitHub answers about it."""
        row = {
            "state": state,
            "merged_at": merged,
            "head": {
                "ref": ref or branch,
                "sha": sha or git(self.path, "rev-parse", branch),
                "repo": {"full_name": repo},
            },
        }
        self.answers["prs"].setdefault(branch, []).append(row)
        self.say()

    def waits(self, repo=REPO):
        return carries.batch_waits(
            "pr", "master", batches=PATTERN, cwd=self.path, repo=repo
        )

    def ok_holds(self, ok, repo=REPO):
        return carries.carries(
            ok, "pr", "master", batches=PATTERN, cwd=self.path, repo=repo
        )[0]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    return Repo(tmp_path, monkeypatch)


def member_in_batch(repo, batch="claude/batch-a"):
    """
    The PR merged a member's old head, which ``batch`` merged too.

    Returns the OK on the PR from before that merge.
    """
    repo.branch("member")
    repo.commit("member.py")
    repo.branch(batch)
    repo.merge("member", "add member")
    repo.branch("pr")
    ok = repo.commit("mine.py")
    repo.merge("member", "merge member")
    return ok


WAITS_A = ["waits for batch claude/batch-a to land"]


def test_a_closed_batch_with_only_a_member_s_old_head_does_not_wait(repo):
    member_in_batch(repo)
    repo.pr("claude/batch-a")
    assert repo.waits() == []


def test_an_ok_does_not_carry_over_a_closed_batch_s_merge(repo):
    ok = member_in_batch(repo)
    repo.pr("claude/batch-a")
    assert not repo.ok_holds(ok)


def test_own_commits_are_looked_for_in_every_closed_batch(repo):
    """`claude/batch-a` comes first and merged the lower batch's commit."""
    repo.branch("claude/batch-z")
    lower = repo.commit("lower.py")
    repo.commit("late.py")
    repo.branch("claude/batch-a")
    repo.commit("upper.py")
    repo.merge("claude/batch-z")
    repo.branch("pr")
    repo.commit("mine.py")
    repo.merge(lower)
    repo.pr("claude/batch-a")
    repo.pr("claude/batch-z")
    assert repo.waits() == [HELD.format("claude/batch-z")]


@pytest.mark.parametrize("closed", [True, False])
def test_equal_content_does_not_save_an_ok_over_a_closed_batch(repo, closed):
    repo.branch("claude/batch-a")
    side = repo.commit("member.py")
    repo.branch("master")
    git(repo.path, "commit", "-q", "--allow-empty", "-m", "other")
    repo.commit("member.py")  # the same content, by another road
    repo.branch("pr", "master~2")
    ok = repo.commit("mine.py")
    repo.merge(side)
    repo.pr("claude/batch-a", state="closed" if closed else "open")
    tree = carries.merge_tree(repo.path, ok, "master")[0]
    assert tree == git(repo.path, "rev-parse", "pr^{tree}")
    assert repo.ok_holds(ok) is not closed


@pytest.mark.parametrize("state", ["open", "merged", "no PR"])
def test_an_open_merged_or_unpublished_batch_waits_and_carries(repo, state):
    ok = member_in_batch(repo)
    if state == "open":
        repo.pr("claude/batch-a", state="open")
    elif state == "merged":
        repo.pr("claude/batch-a", merged="2026-12-29T00:00:00Z")
    assert repo.waits() == WAITS_A
    assert repo.ok_holds(ok)


@pytest.mark.parametrize("mode", ["fail", "garbage", "hang", "no repository"])
def test_without_an_answer_the_wait_stays_and_the_ok_is_stale(repo, monkeypatch, mode):
    ok = member_in_batch(repo)
    repo.pr("claude/batch-a")
    repo.say(mode=mode)
    monkeypatch.setattr(carries, "GITHUB_TIMEOUT", 1, raising=False)
    name = None if mode == "no repository" else REPO
    assert repo.waits(name) == WAITS_A
    assert not repo.ok_holds(ok, name)


@pytest.mark.parametrize(
    "case", ["reopened as a new PR", "moved since", "full page", "other ref"]
)
def test_an_unclear_answer_waits(repo, case):
    member_in_batch(repo)
    if case == "reopened as a new PR":
        repo.pr("claude/batch-a")
        repo.pr("claude/batch-a", state="open")
    elif case == "moved since":
        repo.pr("claude/batch-a", sha=git(repo.path, "rev-parse", "master"))
    elif case == "full page":
        for _ in range(100):
            repo.pr("claude/batch-a")
    else:
        repo.pr("claude/batch-a")
        repo.pr("claude/batch-a", ref="claude/other")
    assert repo.waits() == WAITS_A


def test_a_fork_s_pr_does_not_count(repo):
    member_in_batch(repo)
    repo.pr("claude/batch-a", repo="someone/pypsa-eur")
    assert repo.waits() == WAITS_A
    repo.pr("claude/batch-a")
    repo.pr("claude/batch-a", state="open", repo="someone/pypsa-eur")
    assert repo.waits() == []


def test_one_holder_that_is_open_is_enough(repo):
    ok = member_in_batch(repo)
    repo.branch("claude/batch-b")
    repo.merge("member", "add member")
    repo.pr("claude/batch-a")
    repo.pr("claude/batch-b", state="open")
    assert repo.waits() == ["waits for batch claude/batch-b to land"]
    assert repo.ok_holds(ok)


def test_github_is_asked_once_per_batch(repo):
    member_in_batch(repo)
    repo.branch("member2")
    repo.commit("two.py")
    git(repo.path, "checkout", "-q", "claude/batch-a")
    repo.merge("member2")
    repo.branch("pr")
    repo.merge("member2")
    repo.pr("claude/batch-a")
    assert repo.waits() == []
    assert (repo.bin / "asked").read_text().split() == [
        "head=MLHaoChang:claude/batch-a"
    ]


HELD = "holds commits of batch {}, which was closed"


def test_a_closed_batch_s_own_merge_blocks(repo):
    repo.branch("member")
    repo.commit("member.py")
    repo.branch("claude/batch-a")
    repo.merge("member")
    repo.branch("pr")
    repo.commit("mine.py")
    repo.merge("claude/batch-a")
    repo.pr("claude/batch-a")
    assert repo.waits() == [HELD.format("claude/batch-a")]


def test_holding_only_the_first_of_a_closed_batch_s_commits_blocks(repo):
    repo.branch("claude/batch-a")
    first = repo.commit("first.py")
    repo.commit("second.py")
    repo.branch("pr")
    repo.commit("mine.py")
    repo.merge(first)
    repo.pr("claude/batch-a")
    assert repo.waits() == [HELD.format("claude/batch-a")]


def test_a_batch_chain_cut_by_a_shallow_clone_waits(repo):
    repo.branch("claude/batch-a")
    first = repo.commit("first.py")
    repo.branch("member")
    repo.commit("member.py")
    repo.branch("claude/batch-a", first)
    second = repo.commit("second.py")
    repo.merge("member")
    repo.branch("pr")
    repo.commit("mine.py")
    repo.merge("member")
    repo.pr("claude/batch-a")
    # The head holds `first` through the member; the chain now ends above it.
    (repo.path / ".git" / "shallow").write_text(second + "\n")
    assert repo.waits() != []


def test_a_merge_of_the_lower_of_two_stacked_closed_batches_blocks(repo):
    repo.branch("claude/batch-a")
    lower = repo.commit("lower.py")
    repo.branch("claude/batch-b", "claude/batch-a")
    repo.commit("upper.py")
    repo.branch("pr")
    repo.commit("mine.py")
    repo.merge(lower)
    repo.pr("claude/batch-a")
    repo.pr("claude/batch-b")
    assert repo.waits() == [HELD.format("claude/batch-a")]


def test_a_batch_merged_into_an_upper_one_still_blocks(repo):
    """It is not the upper batch's own commit, but it is the lower one's."""
    repo.branch("claude/batch-a")
    lower = repo.commit("lower.py")
    repo.branch("claude/batch-b")
    repo.commit("upper.py")
    repo.merge("claude/batch-a")
    repo.branch("pr")
    repo.commit("mine.py")
    repo.merge(lower)
    repo.pr("claude/batch-a")
    repo.pr("claude/batch-b")
    assert repo.waits() == [HELD.format("claude/batch-a")]


def test_a_merge_that_names_the_closed_batch_still_blocks(repo):
    member_in_batch(repo)
    git(repo.path, "commit", "-q", "--amend", "-m", "merge claude/batch-a")
    repo.pr("claude/batch-a")
    lines = repo.waits()
    assert len(lines) == 1 and "it names claude/batch-a" in lines[0]


@pytest.mark.parametrize("args", [["--waits", "pr", "master", "master", PATTERN], []])
def test_the_command_line_takes_the_repository(repo, args):
    ok = member_in_batch(repo)
    repo.pr("claude/batch-a")
    args = args or [ok, "pr", "master", "master", PATTERN]
    script = Path(carries.__file__)
    res = subprocess.run(
        [sys.executable, "-I", str(script), *args, REPO],
        cwd=repo.path,
        capture_output=True,
        text=True,
    )
    if args[0] == "--waits":
        assert (res.returncode, res.stdout) == (0, ""), res.stderr
    else:
        assert res.returncode == 1, res.stdout + res.stderr
