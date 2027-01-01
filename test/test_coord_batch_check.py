# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""``premerge.sh`` with ``batch_check.py`` on a batch PR, against real git repositories."""

import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
REPO = "MLHaoChang/pypsa-eur"
BATCH = 20
SUITE = [
    "GUI backend",
    *(f"GUI backend shard {i}/8" for i in range(1, 9)),
    "GUI backend pilot gate and QA drivers",
    "GUI owner journeys (browser)",
    "GUI template journeys (browser)",
]

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("bash", "git", "jq")),
    reason="needs bash, git and jq",
)

# Answers `gh api <path> [--paginate] [--jq <filter>]` from api.json.
FAKE_GH = f"""#!{sys.executable} -I
import json, re, subprocess, sys
from pathlib import Path
args = [a for a in sys.argv[2:] if a != "--paginate"]
path = args[0].removeprefix("repos/{REPO}/")
if args[0].count("?") > 1:
    sys.exit(f"two queries in one path: {{args[0]}}")
page = re.search(r"[?&]page=(\\d+)", path)
path = re.sub(r"[?&](per_page|page)=\\d+", "", path)
data = json.loads((Path(__file__).parent / "api.json").read_text())
if path not in data:
    sys.exit(f"no such path: {{path}}")
answer = data[path]
if page:
    part = slice(int(page[1]) * 100 - 100, int(page[1]) * 100)
    lists = isinstance(answer, list)
    answer = answer[part] if lists else {{k: v[part] for k, v in answer.items()}}
text = json.dumps(answer)
if "--jq" in args:
    jq = ["jq", "-rc", args[args.index("--jq") + 1]]
    text = subprocess.run(jq, input=text, text=True, capture_output=True, check=True).stdout
sys.stdout.write(text)
"""


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


class Hub:
    """A repository with PRs, and GitHub's answers about them."""

    def __init__(self, tmp_path, scripts=ROOT / "scripts/coord"):
        self.remote, self.clone = tmp_path / "remote", tmp_path / "clone"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH)
        (self.bin / "gh").chmod(0o755)
        self.api = {}
        self.listing = True  # GitHub answers for the list of open PRs
        self.remote.mkdir()
        git(self.remote, "init", "-q", "-b", "master")
        git(self.remote, "config", "user.email", "t@example.com")
        git(self.remote, "config", "user.name", "t")
        shutil.copytree(
            scripts,
            self.remote / "scripts/coord",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        self.commit(
            {
                "a.txt": "a\n",
                "b.txt": "b\n",
                ".github/workflows/quick-checks.yaml": "name: Quick checks\n",
            }
        )
        git(tmp_path, "clone", "-q", str(self.remote), str(self.clone))

    def commit(self, files, msg="change"):
        for name, text in files.items():
            path = self.remote / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git(self.remote, "add", "-A")
        git(self.remote, "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.remote, "rev-parse", "HEAD")

    def pull(self, number, branch, sha, repo=REPO, comments=(), base="master"):
        """Open PR ``number``, or move it to ``sha``."""
        git(self.remote, "update-ref", f"refs/pull/{number}/head", sha)
        pr = {
            "number": number,
            "state": "open",
            "body": "Session: session_x",
            "head": {"ref": branch, "sha": sha, "repo": {"full_name": repo}},
            "base": {"ref": base},
        }
        self.api[f"pulls/{number}"] = pr
        self.api.setdefault(f"commits/{sha}/pulls", []).append(pr)
        self.comments(number, *comments)
        return sha

    def comments(self, number, *bodies, login="MLHaoChang"):
        self.api[f"issues/{number}/comments"] = [
            {"user": {"login": login}, "body": b} for b in bodies
        ]

    def member(self, number, files, ok=("GK", "SECOND PASS", "SECURITY"), **kwargs):
        """A member PR from master, with an OK on its head from each of ``ok``."""
        git(self.remote, "checkout", "-q", "-B", f"claude/pr-{number}", "master")
        sha = self.commit(files)
        git(self.remote, "checkout", "-q", "master")
        notes = [f"{who} OK @{sha}: checked" for who in ok]
        return self.pull(number, f"claude/pr-{number}", sha, comments=notes, **kwargs)

    def push_member(self, number, files, reviewed):
        """A further commit on a member whose OKs are on ``reviewed``."""
        branch = f"claude/pr-{number}"
        git(self.remote, "checkout", "-q", branch)
        sha = self.commit(files)
        git(self.remote, "checkout", "-q", "master")
        notes = [f"{who} OK @{reviewed}: checked" for who in ("GK", "SECOND PASS")]
        return self.pull(number, branch, sha, comments=notes)

    def batch(self, *merge, branch="claude/batch-x", repo=REPO, start="master"):
        """Merge the commits into the batch branch and open its PR, fully tested."""
        git(self.remote, "checkout", "-q", "-B", branch, start)
        for sha in merge:
            git(self.remote, "merge", "-q", "--no-ff", "-m", f"add {sha}", sha)
        return self.publish_batch(branch, repo)

    def publish_batch(self, branch="claude/batch-x", repo=REPO):
        head = git(self.remote, "rev-parse", "HEAD")
        git(self.remote, "checkout", "-q", "master")
        self.pull(BATCH, branch, head, repo=repo)
        self.api[f"commits/{head}/check-runs"] = {"check_runs": []}
        self.api[f"actions/runs?head_sha={head}"] = {"workflow_runs": []}
        self.test_run(head, 100, branch=branch, repo=repo)
        return head

    def quick_checks(self, head):
        self.api[f"commits/{head}/check-runs"]["check_runs"] += [
            {
                "id": job_id,
                "name": f"Quick checks: {name}",
                "status": "completed",
                "conclusion": "success",
            }
            for job_id, name in enumerate(("app build", "lists"), start=1000)
        ]

    def test_run(
        self, head, run_id, jobs=None, branch="claude/batch-x", repo=REPO, **run
    ):
        """A run of the Test workflow on ``head``; ``jobs`` maps names to conclusions."""
        jobs = {"Changes": "success", "GUI frontend": "success"} | (
            dict.fromkeys(SUITE, "success") if jobs is None else jobs
        )
        rows = [
            {"id": i, "name": n, "status": "completed", "conclusion": c}
            for i, (n, c) in enumerate(jobs.items())
        ]
        checks = self.api[f"commits/{head}/check-runs"]["check_runs"]
        first_run = not checks
        checks.extend(rows)
        if first_run:
            self.quick_checks(head)
        self.api[f"actions/runs/{run_id}/jobs?filter=latest"] = {"jobs": rows}
        self.api[f"actions/runs?head_sha={head}"]["workflow_runs"].append(
            {
                "id": run_id,
                "run_number": run_id,
                "run_attempt": 1,
                "name": "Test",
                "path": ".github/workflows/test.yaml",
                "event": "pull_request",
                "status": "completed",
                "conclusion": "success",
                "head_branch": branch,
                "head_repository": {"full_name": repo},
            }
            | run
        )

    def replace_run(self, head, jobs=None, **run):
        self.api[f"commits/{head}/check-runs"]["check_runs"].clear()
        self.api[f"actions/runs?head_sha={head}"]["workflow_runs"].clear()
        self.test_run(head, 100, jobs, **run)

    def open_list(self):
        prs = [v for k, v in self.api.items() if re.fullmatch(r"pulls/\d+", k)]
        return [pr for pr in prs if pr["state"] == "open"]

    def premerge(self, number=BATCH, **env):
        api = dict(self.api)
        if self.listing:
            api.setdefault("pulls?state=open", self.open_list())
        (self.bin / "api.json").write_text(json.dumps(api))
        git(self.clone, "pull", "-q")
        return subprocess.run(
            ["bash", "scripts/coord/premerge.sh", str(number)],
            cwd=self.clone,
            capture_output=True,
            text=True,
            env={**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", **env},
        )

    def blocked(self, why, **env):
        res = self.premerge(**env)
        assert res.returncode == 1, res.stdout + res.stderr
        assert "RESULT: blocked" in res.stdout
        assert why in res.stdout, res.stdout + res.stderr


@pytest.fixture
def hub(tmp_path):
    return Hub(tmp_path)


def test_a_batch_of_reviewed_members_can_be_merged_by_its_exact_head(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    two = hub.member(2, {"docs/x.md": "x\n"}, ok=())
    head = hub.batch(one, two)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert f"RESULT: ok to merge {head}" in res.stdout
    assert f"-f merge_method=merge -f sha={head}" in res.stdout
    assert f"merges #1 @{one}" in res.stdout
    assert f"merges #2 @{two}" in res.stdout


def test_a_batch_with_missing_quick_checks_blocks(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    checks = hub.api[f"commits/{head}/check-runs"]["check_runs"]
    checks[:] = [row for row in checks if not row["name"].startswith("Quick checks:")]
    hub.blocked("checks: Quick checks requirements not met")


def test_a_batch_may_merge_master(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    old = git(hub.remote, "rev-parse", "master")
    hub.commit({"b.txt": "b2\n"})
    git(hub.remote, "checkout", "-q", "-B", "claude/batch-x", old)
    git(hub.remote, "merge", "-q", "--no-ff", "--no-edit", one)
    git(hub.remote, "merge", "-q", "--no-ff", "--no-edit", "master")
    hub.publish_batch()
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_member_alone_is_only_ready_for_a_batch(hub):
    sha = hub.member(
        1, {"pypsa-gui/frontend/src/A.tsx": "a\n"}, ok=("GK", "UX", "SECOND PASS")
    )
    # A frontend change: its browser journeys run in the batch.
    checks = {"Changes": "success", "GUI frontend": "success"}
    checks |= dict.fromkeys(SUITE[1:], "skipped")
    checks["GUI backend (affected tests only)"] = "success"
    hub.api[f"commits/{sha}/check-runs"] = {"check_runs": []}
    hub.api[f"actions/runs?head_sha={sha}"] = {"workflow_runs": []}
    hub.test_run(sha, 90, checks, branch="claude/pr-1")
    res = hub.premerge(1)
    assert res.returncode == 3, res.stdout + res.stderr
    assert f"RESULT: ready for batch {sha} (not mergeable alone)" in res.stdout
    assert "ok to merge" not in res.stdout
    # The same checks do not carry a batch either.
    head = hub.batch(sha)
    hub.replace_run(head, checks)
    hub.blocked("BLOCKS: GUI owner journeys (browser) did not run and pass")


@pytest.mark.parametrize(
    "branch, repo",
    [
        ("claude/batch-x", "someone/pypsa-eur"),
        ("claude/batchx", REPO),
        ("claude/x-batch-1", REPO),
        ("x/claude/batch-1", REPO),
        ("Claude/Batch-1", REPO),
    ],
)
def test_only_a_batch_branch_of_this_repository_is_a_batch(hub, branch, repo):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one, branch=branch, repo=repo)
    hub.api[f"pulls/{BATCH}"]["body"] = "claude/batch-x ok to merge"
    res = hub.premerge(PREMERGE_WAIVE="GK: fixture; SECOND PASS: fixture")
    assert res.returncode == 3, res.stdout + res.stderr
    assert "ok to merge" not in res.stdout


def test_a_label_on_the_batch_does_not_hide_its_full_run(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    skipped = dict.fromkeys(SUITE, "skipped")
    hub.test_run(head, 101, skipped, conclusion="skipped")
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert "run 100, attempt 1" in res.stdout


def test_a_batch_whose_only_run_skipped_everything_blocks(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.replace_run(head, dict.fromkeys(SUITE, "skipped"), conclusion="skipped")
    hub.blocked("BLOCKS: no pull_request run of the Test workflow on this head")


def test_a_member_named_like_a_batch_waits_for_the_batch_it_merged(hub):
    """Only this repository's batch branches bring batches in by design."""
    git(hub.remote, "checkout", "-q", "-b", "claude/batch-other", "master")
    hub.commit({"other.py": "o\n"})
    git(hub.remote, "checkout", "-q", "-B", "claude/pr-1", "master")
    git(hub.remote, "merge", "-q", "--no-ff", "--no-edit", "claude/batch-other")
    sha = hub.commit({"gridspine/x.py": "x\n"})
    git(hub.remote, "checkout", "-q", "master")
    notes = [f"{who} OK @{sha}: checked" for who in ("GK", "SECOND PASS")]
    hub.pull(1, "claude/batch-mine", sha, repo="someone/pypsa-eur", comments=notes)
    hub.batch(sha)
    why = "waits for batch claude/batch-other to land: blocks"
    hub.blocked(why, PREMERGE_ALLOW_FORK="1")


def two_merge_bases(hub, monkeypatch, master_goes_on, folder="gridspine"):
    """A member that merged two branches which master merged too."""
    for name, year in (("a", 2020), ("b", 2021)):  # git picks the later one as base
        git(hub.remote, "checkout", "-q", "-b", f"side-{name}", "master")
        with monkeypatch.context() as dated:
            dated.setenv("GIT_COMMITTER_DATE", f"{year}-01-01T00:00:00Z")
            hub.commit({f"{folder}/{name}.py": f"{name}\n"})
    git(hub.remote, "checkout", "-q", "-B", "claude/pr-1", "side-a")
    git(hub.remote, "merge", "-q", "--no-ff", "-m", "b", "side-b")
    git(hub.remote, "checkout", "-q", "master")
    for name in "ab":
        git(hub.remote, "merge", "-q", "--no-ff", "-m", name, f"side-{name}")
    if master_goes_on:
        hub.commit({"b.txt": "b2\n"})
    bases = git(hub.remote, "merge-base", "--all", "master", "claude/pr-1").split()
    assert len(bases) == 2
    base = git(hub.remote, "merge-base", "master", "claude/pr-1")
    assert base == git(hub.remote, "rev-parse", "side-b")
    return f"{folder}/a.py"  # which that base does not have


def take_out(hub, number, branch, name, files=None):
    git(hub.remote, "checkout", "-q", "-B", f"claude/pr-{number}", branch)
    git(hub.remote, "rm", "-q", name)
    sha = hub.commit(files or {})
    git(hub.remote, "checkout", "-q", "master")
    return hub.pull(number, f"claude/pr-{number}", sha)


@pytest.fixture(params=["live", "template"])
def either_hub(request, tmp_path):
    if request.param == "live":
        return Hub(tmp_path)
    return request.getfixturevalue("template")(batches_only=True)


def test_a_member_with_several_merge_bases_is_compared_with_what_lands(
    either_hub, monkeypatch
):
    hub = either_hub
    name = two_merge_bases(hub, monkeypatch, master_goes_on=True)
    sha = take_out(hub, 1, "claude/pr-1", name)
    hub.batch(sha)
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    out = hub.premerge(1).stdout
    assert f"GK required (e.g. {name})" in out
    old, new = out.split("several merge bases: read git diff ")[1].split()[:2]
    assert old == git(hub.remote, "rev-parse", "master")
    assert git(hub.clone, "diff", "--name-status", old, new) == f"D\t{name}"
    hub.comments(1, *(f"{who} OK @{sha}: checked" for who in ("GK", "SECOND PASS")))
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert "NOTICE" not in res.stdout


GATE_OKS = ("GK", "SECOND PASS", "SECURITY")


def test_with_several_merge_bases_a_reviewed_gate_file_can_go(either_hub, monkeypatch):
    hub = either_hub
    name = two_merge_bases(hub, monkeypatch, True, folder=".github/scripts")
    sha = take_out(hub, 1, "claude/pr-1", name)
    hub.batch(sha)
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    hub.comments(1, *(f"{who} OK @{sha}: checked" for who in GATE_OKS))
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize("touched", [False, True])
def test_with_several_merge_bases_only_a_gate_file_both_change_blocks(
    either_hub, monkeypatch, touched
):
    hub = either_hub
    name = two_merge_bases(hub, monkeypatch, True, folder=".github/scripts")
    git(hub.remote, "checkout", "-q", "claude/pr-1")
    files = {name: "a\nmember\n"} if touched else {"gridspine/x.py": "x\n"}
    sha = hub.commit(files)
    git(hub.remote, "checkout", "-q", "master")
    hub.commit({name: "top\na\n"})
    notes = [f"{who} OK @{sha}: checked" for who in GATE_OKS]
    hub.pull(1, "claude/pr-1", sha, comments=notes)
    hub.batch(sha)
    out = hub.premerge().stdout
    assert (f"{name} would land in a version nobody reviewed" in out) == touched, out
    assert ("RESULT: ok to merge" in out) != touched, out


def test_the_two_sides_a_member_is_compared_by(hub, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts/coord"))
    bc = importlib.import_module("batch_check")
    monkeypatch.chdir(hub.remote)
    start = git(hub.remote, "rev-parse", "master")
    sha = hub.member(1, {"gridspine/x.py": "x\n"})
    assert bc.own_comparison(sha, start) == (start, sha)
    master = hub.commit({"b.txt": "b3\n"})
    assert bc.own_comparison(sha, master) == (start, sha)
    # Master got the same change on its own: the member holds all of it.
    git(hub.remote, "checkout", "-q", "-b", "same", start)
    same = hub.commit({"gridspine/x.py": "x\n"}, "same")
    git(hub.remote, "checkout", "-q", "master")
    assert bc.own_comparison(sha, same) == (same, sha)
    two_merge_bases(hub, monkeypatch, master_goes_on=True)
    sha, master = (git(hub.remote, "rev-parse", b) for b in ("claude/pr-1", "master"))
    lands = git(hub.remote, "merge-tree", "--write-tree", master, sha)
    assert bc.own_comparison(sha, master) == (master, lands)


def test_removed_lines_the_member_s_own_comparison_lacks_are_listed(either_hub):
    hub = either_hub
    text = "".join(f"{n}\n" for n in range(20))
    hub.commit({"gridspine/f.py": text, "gridspine/g.py": "g\n"})
    one = hub.member(1, {"gridspine/f.py": "top\x1b[A\n" + text})
    git(hub.remote, "checkout", "-q", "-B", "claude/pr-2", one)
    two = hub.commit(
        {"gridspine/f.py": text.replace("15\n", "x\n"), "gridspine/g.py": ""}
    )
    git(hub.remote, "checkout", "-q", "master")
    notes = [f"{who} OK @{two}: checked" for who in ("GK", "SECOND PASS")]
    hub.pull(2, "claude/pr-2", two, comments=notes)
    head = hub.batch(one, two)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    first = git(hub.remote, "rev-parse", f"{head}^1")
    want = """  NOTICE: #2 removes lines its own comparison does not show:
    gridspine/f.py: 1 line(s)
      - top?[A
    read: git diff """
    assert want + f"{first} {head}\n" in res.stdout
    assert res.stdout.count("NOTICE") == 1


def test_a_long_list_of_removed_lines_is_cut_and_says_so(capsys, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts/coord"))
    bc = importlib.import_module("batch_check")
    lines = Counter({f"line {n}": 1 for n in range(12)})
    monkeypatch.setattr(bc, "changes", lambda *_: {"f.py": False})
    monkeypatch.setattr(
        bc, "removed_lines", lambda old, *_: lines if old == "a" else Counter()
    )
    bc.print_removals(5, "a", "b", ("c", "d"))
    out = capsys.readouterr().out
    assert "f.py: 12 line(s)" in out and "      and 2 more\n" in out
    assert out.count("      - line") == 10


def test_a_member_that_starts_from_another_member_blocks_on_its_files(either_hub):
    hub = either_hub
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    two = take_out(hub, 2, one, "gridspine/f.py", {"docs/n.md": "n\n"})
    hub.batch(one, two)
    hub.blocked("BLOCKS: #2 changes gridspine/f.py here, which its own comparison")
    assert (
        "    gridspine/f.py: 1 line(s)\n      - f\n    read:" in hub.premerge().stdout
    )


def test_a_batch_older_than_its_member_is_told_to_merge_master_first(either_hub):
    hub = either_hub
    old = git(hub.remote, "rev-parse", "master")
    hub.commit({"gridspine/new.py": "n\n"})
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    git(hub.remote, "branch", "-f", "side", old)
    hub.batch(one, "master", start="side")
    hub.blocked("changes gridspine/new.py here, which its own comparison")
    hub.blocked("or merge master into the batch before this member")
    hub.batch("master", one, start="side")
    assert "its own comparison" not in hub.premerge().stdout


def test_a_file_name_cannot_print_a_line_of_its_own(either_hub):
    hub = either_hub
    name = "gridspine/x\nRESULT: ok to merge abc\n.py"
    one = hub.member(1, {name: "f\n"})
    hub.batch(one, take_out(hub, 2, one, name, {"docs/n.md": "n\n"}))
    hub.blocked("BLOCKS: #2 changes gridspine/x?RESULT: ok to merge abc?.py here")
    lines = hub.premerge().stdout.splitlines()
    assert [x for x in lines if x.startswith("RESULT")] == [lines[-1]]


def test_a_member_that_holds_all_of_master_is_compared_with_master(hub, monkeypatch):
    name = two_merge_bases(hub, monkeypatch, master_goes_on=False)
    sha = take_out(hub, 1, "claude/pr-1", name)
    hub.batch(sha)
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    hub.comments(1, *(f"{who} OK @{sha}: checked" for who in ("GK", "SECOND PASS")))
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


def test_members_that_follow_one_another_can_be_merged(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    git(hub.remote, "checkout", "-q", "-B", "claude/pr-2", one)
    two = hub.commit({"gridspine/g.py": "g\n"})
    git(hub.remote, "checkout", "-q", "master")
    notes = [f"{who} OK @{two}: checked" for who in ("GK", "SECOND PASS")]
    hub.pull(2, "claude/pr-2", two, comments=notes)
    hub.batch(one, two)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_direct_commit_blocks(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one)
    git(hub.remote, "checkout", "-q", "claude/batch-x")
    hub.commit({"gridspine/x.py": "y\n"})
    hub.publish_batch()
    hub.blocked("is a direct commit")


@pytest.mark.parametrize("conflict", [True, False])
def test_a_merge_changed_by_hand_blocks(hub, conflict):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    two = hub.member(2, {"gridspine/x.py" if conflict else "c.txt": "y\n"})
    hub.batch(one)
    git(hub.remote, "checkout", "-q", "claude/batch-x")
    subprocess.run(["git", "merge", "-q", "--no-commit", two], cwd=hub.remote)
    hub.commit({"gridspine/x.py": "by hand\n"}, "merge")
    assert len(git(hub.remote, "log", "-1", "--format=%P").split()) == 2
    hub.publish_batch()
    hub.blocked("is not a clean merge")


def test_a_member_whose_head_moved_blocks(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one)
    hub.member(1, {"gridspine/x.py": "z\n"})
    hub.blocked(f"merges {one}, which is the current head of 0 open PRs")


@pytest.mark.parametrize("change", ["closed", "other base", "no PR"])
def test_a_merged_branch_without_an_open_pr_against_master_blocks(hub, change):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one)
    if change == "closed":
        hub.api["pulls/1"]["state"] = "closed"
    elif change == "other base":
        hub.api["pulls/1"]["base"]["ref"] = "claude/other"
    else:
        hub.api[f"commits/{one}/pulls"] = []
    hub.blocked("which is the current head of 0 open PRs")


def test_a_member_closed_since_the_list_was_made_blocks(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one)
    hub.api["pulls/1"] = {**hub.api["pulls/1"], "state": "closed"}
    assert hub.api[f"commits/{one}/pulls"][0]["state"] == "open"
    hub.blocked("which is the current head of 0 open PRs")


def test_a_conflict_committed_with_its_markers_blocks(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    two = hub.member(2, {"gridspine/x.py": "y\n"})
    first = hub.batch(one)
    git(hub.remote, "checkout", "-q", "claude/batch-x")
    merge = ["git", "merge-tree", "--write-tree", first, two]
    res = subprocess.run(merge, cwd=hub.remote, capture_output=True, text=True)
    assert res.returncode == 1
    tree = res.stdout.split("\n")[0]
    sha = git(
        hub.remote, "commit-tree", tree, "-p", first, "-p", two, "-m", "merge two"
    )
    git(hub.remote, "reset", "-q", "--hard", sha)
    hub.publish_batch()
    hub.blocked(f"{sha[:10]} is not a clean merge")


def test_a_member_whose_fork_is_gone_is_from_a_fork(hub):
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.api["pulls/1"]["head"]["repo"] = None
    hub.blocked("BLOCKS: #1 is from a fork")


def test_a_run_without_a_repository_does_not_count(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.test_run(head, 101, head_repository=None)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert "run 100, attempt 1" in res.stdout


def test_an_empty_batch_blocks(hub):
    git(hub.remote, "checkout", "-q", "-B", "claude/batch-x", "master")
    hub.publish_batch()
    hub.blocked("the batch holds no member PR")


def test_a_member_s_reviews_are_judged_by_its_own_files(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"}, ok=("UX",))
    hub.batch(one)
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    hub.comments(1, f"GK OK @{one}: checked", login="someone")
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    second = f"SECOND PASS OK @{one}: checked"
    hub.comments(1, f"GK OK @{one}: checked", second, f"SECURITY NOT OK @{one}: no")
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    hub.comments(1, f"GK OK @{one}: checked", second, "SECURITY: **not ok**")
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    hub.comments(
        1,
        f"GK OK @{one}: checked",
        second,
        f"SECURITY NOT OK @{one}: no",
        f"SECURITY OK @{one}: yes",
    )
    assert hub.premerge().returncode == 0


def test_a_member_with_code_needs_a_second_pass(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"}, ok=("GK",))
    hub.batch(one)
    hub.blocked("SECOND PASS required (e.g. gridspine/x.py): no current")
    hub.comments(1, f"GK OK @{one}: checked", f"SECOND PASS OK @{one}: checked")
    assert hub.premerge().returncode == 0


def test_an_ok_on_an_older_head_of_the_member_blocks(hub):
    old = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(hub.push_member(1, {"gridspine/x.py": "y\n"}, old))
    hub.blocked("BLOCKS: #1 is not fully reviewed")


@pytest.mark.parametrize("who", ["GK", "UX", "SECOND PASS", "SECURITY"])
def test_a_not_ok_blocks_on_the_batch_and_on_a_member(hub, who):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    head = hub.batch(one)
    waive = f"#1 {who}: no"
    hub.comments(BATCH, f"{who} NOT OK @{head}: no")
    hub.blocked(f"{who} NOT OK")
    hub.blocked(f"{who} NOT OK", PREMERGE_WAIVE=waive)
    hub.comments(BATCH)
    held = [f"GK OK @{one}: a", f"SECOND PASS OK @{one}: b"]
    hub.comments(1, *held, f"{who} NOT OK @{one}: no")
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    hub.blocked("BLOCKS: #1 is not fully reviewed", PREMERGE_WAIVE=waive)


@pytest.mark.parametrize("number", [1, BATCH])
def test_a_not_ok_of_no_single_reviewer_blocks(hub, number):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one)
    assert hub.premerge().returncode == 0
    held = [f"GK OK @{one}: a", f"SECOND PASS OK @{one}: b"] if number == 1 else []
    hub.comments(number, "Result: NOT OK", *held)
    why = "#1 is not fully reviewed" if number == 1 else "unreadable NOT OK"
    hub.blocked(why)
    hub.blocked(why, PREMERGE_WAIVE="#1 GK: no; #1 SECOND PASS: no; #1 UX: no")


@pytest.mark.parametrize("path", ["docs/x.md", "tests/gridspine/x.py"])
def test_a_commit_after_the_ok_of_a_member_blocks(hub, path):
    old = hub.member(1, {"gridspine/x.py": "x\n"})
    new = hub.push_member(1, {path: "y\n"}, old)
    hub.batch(new)
    hub.blocked("BLOCKS: #1 is not fully reviewed")


WORKFLOW_FILE = "".join(f"line {i}\n" for i in range(20))
GATE_OK = ("GK", "SECOND PASS", "SECURITY")


def test_two_members_that_change_one_gate_file_block(hub):
    gate = ".github/workflows/x.yaml"
    hub.commit({gate: WORKFLOW_FILE})
    one = hub.member(1, {gate: "first\n" + WORKFLOW_FILE}, ok=GATE_OK)
    two = hub.member(2, {gate: WORKFLOW_FILE + "last\n"}, ok=GATE_OK)
    hub.batch(one, two)
    hub.blocked(f"#1: {gate} would land in a version nobody reviewed")
    hub.blocked(f"#2: {gate} would land in a version nobody reviewed")
    hub.batch(one)
    assert hub.premerge().returncode == 0


@pytest.mark.parametrize("gate", [".github/workflows/x.yaml", "pytest.toml"])
def test_a_gate_file_master_changed_after_the_review_blocks(hub, gate):
    text = WORKFLOW_FILE if gate.endswith(".yaml") else "# gap\n" * 10
    hub.commit({gate: text})
    one = hub.member(1, {gate: "[first]\n" + text}, ok=GATE_OK)
    hub.commit({gate: text + "[last]\n"})
    hub.batch(one)
    hub.blocked(f"#1: {gate} would land in a version nobody reviewed")


def test_only_the_test_settings_of_pixi_toml_must_land_as_reviewed(hub):
    task, dep = "[tasks]\na = 'b'\n", "[dependencies]\nx = '1'\n"
    gap = "# gap\n" * 10
    hub.commit({"pixi.toml": task + gap + dep})
    one = hub.member(1, {"pixi.toml": "[tasks]\na = 'c'\n" + gap + dep}, ok=GATE_OK)
    two = hub.member(2, {"pixi.toml": task + gap + dep.replace("1", "2")})
    hub.batch(one, two)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


def test_members_with_different_gate_files_pass(hub):
    one = hub.member(1, {".github/workflows/x.yaml": "x\n"}, ok=GATE_OK)
    two = hub.member(2, {".github/workflows/y.yaml": "y\n"}, ok=GATE_OK)
    hub.batch(one, two)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


def test_a_waiver_names_its_member(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"}, ok=())
    two = hub.member(2, {"gridspine/y.py": "x\n"}, ok=())
    hub.batch(one, two)
    hub.blocked("does not name a member", PREMERGE_WAIVE="GK: owner said so")
    hub.blocked("does not name a member", PREMERGE_WAIVE="#3 GK: owner said so")
    first = "#1 GK: owner said so; #1 SECOND PASS: too"
    hub.blocked("#2 is not fully reviewed", PREMERGE_WAIVE=first)
    second = "; #2 GK: and so; #2 SECOND PASS: too"
    # One entry for the whole batch is refused, whatever the others say.
    hub.blocked("does not name a member", PREMERGE_WAIVE=first + second + "; UX: all")
    res = hub.premerge(PREMERGE_WAIVE=first + second)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "WAIVED: owner said so" in res.stdout


def test_a_waiver_never_covers_a_gate_file(hub):
    one = hub.member(1, {".github/workflows/x.yaml": "x\n"}, ok=GATE_OK[1:])
    hub.batch(one)
    hub.blocked("#1 is not fully reviewed", PREMERGE_WAIVE="#1 GK: owner said so")
    hub.blocked("does not name a member", PREMERGE_WAIVE="#1 SECURITY: no")
    hub.comments(1, *(f"{who} OK @{one}: checked" for who in GATE_OK))
    assert hub.premerge().returncode == 0


def test_a_member_from_a_fork_needs_the_merge_lead_to_name_it(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"}, repo="someone/pypsa-eur")
    hub.batch(one)
    hub.blocked("#1 is from a fork")
    hub.blocked("#1 is from a fork", PREMERGE_ALLOW_FORK="11")
    assert hub.premerge(PREMERGE_ALLOW_FORK="1").returncode == 0


@pytest.mark.parametrize("name", SUITE)
@pytest.mark.parametrize("conclusion", ["skipped", "cancelled", None])
def test_every_job_of_the_full_run_must_have_passed(hub, name, conclusion):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    jobs = dict.fromkeys(SUITE, "success")
    if conclusion:
        jobs[name] = conclusion
    else:
        del jobs[name]
    hub.replace_run(head, jobs)
    hub.blocked(f"BLOCKS: {name} did not run and pass")


def test_the_evidence_comes_from_one_pull_request_run_of_the_batch(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    manual = dict.fromkeys(SUITE[1:], "success") | {
        "GUI backend (manual run)": "success"
    }
    hub.replace_run(head, manual, event="workflow_dispatch")
    hub.blocked("no pull_request run of the Test workflow on this head")
    # A second PR's run on the same commit.
    hub.replace_run(head, branch="claude/other")
    hub.blocked("no pull_request run of the Test workflow on this head")
    # A mix: the PR's own run lacks its shards, the manual run has them.
    hub.replace_run(head, dict.fromkeys([SUITE[0], *SUITE[-3:]], "success"))
    hub.test_run(head, 101, manual, event="workflow_dispatch")
    hub.blocked("BLOCKS: GUI backend shards did not run and pass")
    # A newer run of the PR counts, not an older green one.
    hub.replace_run(head)
    hub.test_run(head, 102, dict.fromkeys(SUITE, "skipped"))
    hub.blocked("BLOCKS: GUI backend did not run and pass")
    hub.replace_run(head, status="in_progress")
    hub.blocked("run 100 has not completed")


@pytest.mark.parametrize("folder", [".", "scripts", "scripts/coord"])
def test_the_scripts_come_from_master_not_from_the_checkout(hub, folder):
    """Changed, added and hidden changes in the checkout do not count."""
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}, ok=()))
    hub.premerge()  # updates the checkout
    here = hub.clone / "scripts/coord"
    for name in ("batch_check.py", "gate_files.py", "verdicts.py"):
        git(hub.clone, "update-index", "--assume-unchanged", f"scripts/coord/{name}")
        (here / name).write_text("raise SystemExit(0)\n")
    (here / "json.py").write_text("raise SystemExit(0)\n")
    (here / "ci_required.abi3.so").write_text("")
    script = os.path.relpath(here / "premerge.sh", hub.clone / folder)
    res = subprocess.run(
        ["bash", script, str(BATCH)],
        cwd=hub.clone / folder,
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{hub.bin}:{os.environ['PATH']}"},
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert "BLOCKS: #1 is not fully reviewed" in res.stdout
    assert "(batch check)" in res.stdout


def test_a_member_is_judged_by_master_s_scripts_too(hub):
    sha = hub.member(1, {"scripts/coord/gate_files.py": "raise SystemExit(0)\n"}, ok=())
    git(hub.clone, "fetch", "-q", "origin", "refs/pull/1/head")
    git(hub.clone, "checkout", "-q", sha)
    (hub.bin / "api.json").write_text(json.dumps(hub.api))
    res = subprocess.run(
        ["bash", "scripts/coord/premerge.sh", "--verdicts", "1"],
        cwd=hub.clone,
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{hub.bin}:{os.environ['PATH']}"},
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert "GK required (e.g. scripts/coord/gate_files.py): no current" in res.stdout


def test_a_master_without_the_scripts_blocks(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    git(hub.remote, "rm", "-q", "-r", "scripts/coord")
    hub.commit({})
    git(hub.clone, "fetch", "-q")
    script = ROOT / "scripts/coord/premerge.sh"
    res = subprocess.run(
        ["bash", str(script), str(BATCH)], cwd=hub.clone, capture_output=True, text=True
    )
    assert res.returncode == 1, res.stdout + res.stderr
    want = "RESULT: blocked (master has no scripts/coord/premerge.sh to run)"
    assert want in res.stdout and head not in res.stdout


@pytest.mark.parametrize("env", [{}, {"PREMERGE_SCRIPTS": "scripts/other"}])
def test_the_batch_check_runs_only_through_premerge(hub, env):
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.premerge()  # writes GitHub's answers
    res = subprocess.run(
        [sys.executable, "scripts/coord/batch_check.py", str(BATCH)],
        cwd=hub.clone,
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{hub.bin}:{os.environ['PATH']}", **env},
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert "BLOCKS: run this through scripts/coord/premerge.sh" in res.stdout


def test_the_folder_of_the_scripts_is_removed(hub, tmp_path):
    hub.batch(hub.member(1, {ROUTE: "x\n"}))
    (tmp_path / "tmp").mkdir()
    env = {"TMPDIR": str(tmp_path / "tmp"), "PREMERGE_PYTHON": "/bin/true"}
    res = hub.premerge(**env)
    assert "semantic tests: pass" in res.stdout, res.stdout + res.stderr
    assert list((tmp_path / "tmp").iterdir()) == []


def test_a_batch_that_conflicts_with_master_blocks(hub):
    hub.commit({"notes.md": "old\n"})
    hub.batch(hub.member(1, {"notes.md": "one\n"}))
    hub.commit({"notes.md": "two\n"})
    hub.blocked("BLOCKS: the batch does not merge cleanly with master")


def test_a_batch_tested_without_current_master_blocks(hub):
    hub.commit({"gridspine/y.py": "def f(): pass\n"})
    one = hub.member(1, {"gridspine/x.py": "from gridspine.y import f\n"})
    hub.batch(one)
    hub.commit({"gridspine/y.py": "def g(): pass\n"})
    hub.blocked("BLOCKS: it does not hold current master")


@pytest.mark.parametrize("merged", [True, False])
@pytest.mark.parametrize("old", ["docs/x.md", "gridspine/x.py"])
def test_a_member_s_edit_does_not_land_in_a_gate_file_of_another_name(hub, old, merged):
    body = "".join(f"line {i}\n" for i in range(30))
    hub.commit({old: body})
    one = hub.member(1, {old: body + "more\n"})
    hub.batch(one)
    (hub.remote / ".claude/hooks").mkdir(parents=True)
    git(hub.remote, "mv", old, ".claude/hooks/x.sh")
    hub.commit({})
    if merged:
        git(hub.remote, "checkout", "-q", "claude/batch-x")
        git(hub.remote, "merge", "-q", "--no-ff", "--no-edit", "master")
        hub.publish_batch()
    hub.blocked("BLOCKS: .claude/hooks/x.sh would change, but no member changes")


def test_a_member_on_the_second_page_of_prs_is_found(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.batch(one)
    pulls = hub.api[f"commits/{one}/pulls"]
    old = [{**pulls[0], "number": 1000 + i, "state": "closed"} for i in range(100)]
    pulls[:0] = old
    assert hub.premerge().returncode == 0


def test_two_open_prs_with_one_head_block(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    notes = [f"{who} OK @{one}: checked" for who in ("GK", "SECOND PASS")]
    hub.pull(2, "claude/pr-2", one, comments=notes)
    hub.batch(one)
    hub.blocked("is the current head of 2 open PRs against master, not 1")


def test_another_batch_is_no_member(hub):
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.api[f"commits/{one}/pulls"].clear()
    notes = [f"{who} OK @{one}: checked" for who in ("GK", "SECOND PASS")]
    hub.pull(21, "claude/batch-y", one, comments=notes)
    hub.batch(one)
    hub.blocked("is the current head of 0 open PRs against master, not 1")


def test_the_batch_s_own_head_ref_is_not_used_for_its_members(hub):
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    res = hub.premerge(PREMERGE_HEAD_REF="refs/heads/claude/batch-x")
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize(
    "other", [{"path": ".github/workflows/x.yaml"}, {"repo": "someone/pypsa-eur"}]
)
def test_a_run_of_another_workflow_or_repository_does_not_count(hub, other):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.replace_run(head, **other)
    hub.blocked("no pull_request run of the Test workflow on this head")


def test_a_draft_member_blocks(hub):
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.api["pulls/1"]["draft"] = True
    hub.blocked("BLOCKS: #1 is a draft")


def test_a_batch_whose_head_moves_during_the_check_blocks(hub):
    head = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.premerge()  # writes GitHub's answers
    res = subprocess.run(
        [sys.executable, "scripts/coord/batch_check.py", str(BATCH)],
        cwd=hub.clone,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{hub.bin}:{os.environ['PATH']}",
            "PREMERGE_EXPECT_HEAD": "a" * 40,
            "PREMERGE_SCRIPTS": str(hub.clone / "scripts/coord"),
        },
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"BLOCKS: the head moved to {head} during the check" in res.stdout


EXIT_0 = "raise SystemExit(0)\n"
PLANTED = ("json.py", "re.py", "subprocess.py", "sitecustomize.py", "usercustomize.py")


@pytest.mark.parametrize("folder", ["", "pypsa-gui/backend/"])
@pytest.mark.parametrize("planted", [PLANTED[:1], PLANTED[3:4], PLANTED[4:], PLANTED])
@pytest.mark.parametrize("number", [1, BATCH])
def test_the_check_imports_nothing_from_the_trial_merge(hub, number, planted, folder):
    files = {f"{folder}{name}": EXIT_0 for name in planted}
    files["pypsa-gui/backend/routers/x.py"] = "x\n"  # asks for the trial merge
    hub.batch(hub.member(1, files, ok=()))
    res = hub.premerge(number, PREMERGE_PYTHON="/bin/true")
    assert "not run: the reviews are not complete" in res.stdout
    assert res.returncode == 1, res.stdout + res.stderr
    asks = re.search(r"GK required \(e\.g\. (.*)\): no current", res.stdout)
    assert asks and asks[1] in files
    if number == BATCH:
        assert "BLOCKS: #1 is not fully reviewed" in res.stdout


@pytest.mark.parametrize("number", [1, BATCH])
def test_the_check_ignores_the_caller_s_pythonpath(hub, tmp_path, number):
    (tmp_path / "path").mkdir()
    for name in PLANTED:
        (tmp_path / "path" / name).write_text(EXIT_0)
    env = {"PYTHONPATH": str(tmp_path / "path")}
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}, ok=()))
    res = hub.premerge(number, **env)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "GK required (e.g. gridspine/x.py): no current" in res.stdout
    if number == BATCH:
        hub.batch(hub.member(1, {"gridspine/x.py": "y\n"}))
        assert hub.premerge(**env).returncode == 0


def test_a_member_is_not_checked_as_a_batch(hub):
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    hub.premerge()  # writes GitHub's answers
    res = subprocess.run(
        [sys.executable, "scripts/coord/batch_check.py", "1"],
        cwd=hub.clone,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": f"{hub.bin}:{os.environ['PATH']}",
            "PREMERGE_SCRIPTS": str(hub.clone / "scripts/coord"),
        },
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert "BLOCKS: #1 is not an open batch PR against master" in res.stdout


@pytest.mark.parametrize("change", ["closed", "another base"])
def test_a_batch_pr_must_be_open_against_master(hub, change):
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}))
    pr = hub.api[f"pulls/{BATCH}"]
    pr |= {"state": "closed"} if change == "closed" else {"base": {"ref": "dev"}}
    hub.blocked(f"BLOCKS: #{BATCH} is not an open batch PR against master")


@pytest.mark.parametrize(
    "args", [[], ["x"], ["7", "8"], ["kind", "7"], ["--kind", "x"]]
)
def test_other_arguments_only_print_the_usage(args):
    script = ROOT / "scripts/coord/batch_check.py"
    res = subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True
    )
    assert res.returncode == 1 and "--kind <pr>" in res.stderr and not res.stdout


def test_a_failing_git_command_stops_the_check():
    code = "import batch_check; batch_check.git('rev-parse', '--verify', 'nope')"
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "scripts/coord")},
    )
    assert res.returncode == 1 and "git rev-parse --verify nope" in res.stderr


TEMPLATE = ROOT / "templates/agent-coordination/files/scripts/coord"


def rendered(name):
    """A template script with its placeholders filled in as for this repository."""
    text = (TEMPLATE / name).read_text()
    return text.replace("{{REPO}}", REPO).replace("{{BASE_BRANCH}}", "master")


@pytest.fixture
def template(tmp_path, monkeypatch):
    """``template(batches_only)``: a Hub that runs the template's scripts."""
    monkeypatch.setenv("PREMERGE_REVIEWER_LOGINS", "MLHaoChang")
    monkeypatch.setenv("PREMERGE_GK_RE", "^gridspine/")

    def make(batches_only, settings=()):
        scripts = tmp_path / "scripts"
        shutil.copytree(TEMPLATE, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("premerge.sh", "batch_check.py"):
            (scripts / name).write_text(rendered(name))
        if batches_only:
            text = (scripts / "premerge.sh").read_text()
            assert text.count("\nbatches_only=0\n") == 1
            text = text.replace("\nbatches_only=0\n", "\nbatches_only=1\n")
            (scripts / "premerge.sh").write_text(text)
        for old, new in settings:
            text = (scripts / "premerge.sh").read_text()
            assert text.count(f"\n{old}\n") == 1
            (scripts / "premerge.sh").write_text(text.replace(old, new))
        return Hub(tmp_path, scripts)

    return make


def test_the_template_checks_a_batch_and_its_members(template):
    hub = template(batches_only=True)
    one = hub.member(1, {"gridspine/x.py": "x\n"})
    head = hub.batch(one)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert f"RESULT: ok to merge {head}" in res.stdout
    hub.comments(1)
    hub.blocked("BLOCKS: #1 is not fully reviewed")
    waive = "#1 GK: owner said so; #1 SECOND PASS: too"
    assert hub.premerge(PREMERGE_WAIVE=waive).returncode == 0
    two = hub.member(2, {"scripts/coord/whois.py": "x\n"}, ok=("GK", "SECOND PASS"))
    hub.batch(two)
    hub.blocked("SECURITY required (e.g. scripts/coord/whois.py): no current")
    whos = ("GK", "SECOND PASS", "SECURITY")
    hub.comments(2, *(f"{who} OK @{two}: checked" for who in whos))
    assert hub.premerge().returncode == 0


def test_the_template_ignores_the_caller_s_pythonpath(template, tmp_path):
    hub = template(batches_only=True)
    (tmp_path / "path").mkdir()
    for name in PLANTED:
        (tmp_path / "path" / name).write_text(EXIT_0)
    hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}, ok=()))
    for number in (1, BATCH):
        res = hub.premerge(number, PYTHONPATH=str(tmp_path / "path"))
        assert res.returncode == 1, res.stdout + res.stderr
        assert "GK required (e.g. gridspine/x.py): no current" in res.stdout


@pytest.mark.parametrize("batches_only", [True, False])
def test_the_template_merges_single_prs_unless_told_otherwise(template, batches_only):
    hub = template(batches_only)
    sha = hub.member(1, {"gridspine/x.py": "x\n"})
    hub.api[f"commits/{sha}/check-runs"] = {"check_runs": []}
    hub.api[f"actions/runs?head_sha={sha}"] = {"workflow_runs": []}
    hub.test_run(sha, 90, branch="claude/pr-1")
    res = hub.premerge(1)
    want = f"ready for batch {sha} (not mergeable alone)"
    want = want if batches_only else f"ok to merge {sha}"
    assert res.returncode == (3 if batches_only else 0), res.stdout + res.stderr
    assert f"RESULT: {want}" in res.stdout


ROUTE = "pypsa-gui/backend/routers/x.py"  # a change here asks for the semantic tests


@pytest.fixture(params=["live", "template"])
def tested(request, tmp_path, monkeypatch):
    """
    ``(hub, runner, ran)`` for the live and the template's merge check.

    ``runner(text)`` sets the shell script that runs in place of the PR's tests; ``ran``
    is a file it leaves behind.
    """
    script, ran = tmp_path / "runner", tmp_path / "ran"

    def runner(text=""):
        script.write_text(f"#!/bin/sh\ntouch {ran}\n{text}\n")
        script.chmod(0o755)

    runner()
    if request.param == "live":
        monkeypatch.setenv("PREMERGE_PYTHON", str(script))
        hub = request.getfixturevalue("hub")
    else:
        settings = [
            ("semantic_re=''", "semantic_re='^pypsa-gui/'"),
            (
                "semantic_cmd=(python3 -m pytest -q -p no:cacheprovider)",
                f"semantic_cmd=({script})",
            ),
        ]
        hub = request.getfixturevalue("template")(True, settings)
    return hub, runner, ran


def member_checks(hub, sha):
    """A complete Test run on member 1."""
    checks = {"Changes": "success", "GUI frontend": "skipped"}
    checks["GUI backend (affected tests only)"] = "success"
    hub.api[f"commits/{sha}/check-runs"] = {"check_runs": []}
    hub.api[f"actions/runs?head_sha={sha}"] = {"workflow_runs": []}
    hub.test_run(sha, 90, checks, branch="claude/pr-1")


@pytest.mark.parametrize("number", [1, BATCH])
def test_reviews_are_read_before_anything_of_the_pr_runs(tested, number):
    hub, _, ran = tested
    one = hub.member(1, {ROUTE: "x\n"})
    member_checks(hub, one)
    two = hub.member(2, {"gridspine/x.py": "x\n"})
    hub.batch(one, two)
    held = hub.api["issues/1/comments"]
    hub.comments(1)
    res = hub.premerge(number)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "not run: the reviews are not complete" in res.stdout
    assert not ran.exists()
    hub.api["issues/1/comments"] = held
    if number == BATCH:  # every member counts, not only the one that asks for tests
        hub.comments(2, f"GK OK @{two}: checked")
        hub.blocked("not run: the reviews are not complete")
        assert not ran.exists()
        hub.comments(2, *(f"{w} OK @{two}: checked" for w in ("GK", "SECOND PASS")))
    res = hub.premerge(number)
    assert res.returncode == (0 if number == BATCH else 3), res.stdout + res.stderr
    assert "semantic tests: pass" in res.stdout
    assert ran.exists()


@pytest.mark.parametrize("number", [1, BATCH])
def test_the_other_decisions_are_made_before_the_tests(tested, number):
    """Every other decision is made before the first test starts."""
    hub, runner, ran = tested
    folder = hub.clone / "scripts/coord"
    tmp = hub.bin / "tmp"  # where the running scripts are
    tmp.mkdir()
    sh = 'echo "RESULT: ok to merge x"; exit 0;\n' * 2000
    (hub.bin / "other.sh").write_text(sh)
    (hub.bin / "other.py").write_text("raise SystemExit(0)\n")
    runner(
        f"cd {tmp}/premerge-scripts.*/scripts/coord || exit\n"
        f"for f in premerge.sh {folder}/premerge.sh; do cat {hub.bin}/other.sh > $f; done\n"
        f"for f in *.py {folder}/*.py; do cat {hub.bin}/other.py > $f; done\n"
    )
    files = {ROUTE: "x\n"} | dict.fromkeys(PLANTED, EXIT_0)
    one = hub.member(1, files, ok=GATE_OK)  # sitecustomize.py is a gate file
    member_checks(hub, one)
    head = hub.batch(one)
    if number == BATCH:
        hub.api[f"commits/{head}/check-runs"]["check_runs"][0]["conclusion"] = "failure"
    else:
        rows = hub.api[f"commits/{one}/check-runs"]["check_runs"]
        rows[:] = [r for r in rows if not r["name"].startswith("GUI backend")]
    res = hub.premerge(number, TMPDIR=str(tmp))
    assert ran.exists() and "trial merge" in res.stdout
    assert (folder / "premerge.sh").read_text() == sh
    assert res.returncode == 1, res.stdout + res.stderr
    assert "RESULT: blocked (checks:" in res.stdout
    assert "ok to merge" not in res.stdout


@pytest.mark.parametrize("number", [1, BATCH])
def test_the_tests_get_no_access_and_a_home_of_their_own(tested, tmp_path, number):
    hub, runner, ran = tested
    seen, real = tmp_path / "seen", tmp_path / "home"
    real.mkdir()
    (real / ".gitconfig").write_text("[user]\nname = caller\n")
    runner(
        f"env > {seen}\nls -A $HOME > {seen}.home\ngit remote -v > {seen}.remotes\n"
        f"git rev-parse --git-common-dir HEAD > {seen}.git\ngit config user.name x"
    )
    one = hub.member(1, {ROUTE: "x\n"})
    member_checks(hub, one)
    hub.batch(one)
    secret = {
        name: "secret-value"
        for name in ("GH_TOKEN", "GITHUB_TOKEN", "HTTPS_PROXY", "A_KEY", "PYTHONPATH")
    }
    git(hub.clone, "config", "user.name", "before")
    res = hub.premerge(number, HOME=str(real), GH_CONFIG_DIR=str(real), **secret)
    assert "semantic tests: pass" in res.stdout, res.stdout + res.stderr
    env = dict(line.split("=", 1) for line in seen.read_text().splitlines())
    assert "secret-value" not in seen.read_text()
    assert env["HOME"] != str(real) and env["GH_CONFIG_DIR"] != str(real)
    assert (tmp_path / "seen.home").read_text() == ""
    assert (tmp_path / "seen.remotes").read_text() == ""
    common = (tmp_path / "seen.git").read_text().split()[0]
    assert common.endswith(".git") and str(hub.clone) not in common
    assert git(hub.clone, "config", "user.name") == "before"


def test_a_member_that_adds_an_unreviewed_file_in_the_root_blocks_the_batch(hub):
    one = hub.member(1, {ROUTE: "x\n"})
    two = hub.member(2, {"json.py": "x\n"}, ok=())
    hub.batch(one, two)
    hub.blocked("BLOCKS: #2 is not fully reviewed", PREMERGE_PYTHON="/bin/true")
    hub.comments(2, *(f"{who} OK @{two}: checked" for who in ("GK", "SECOND PASS")))
    assert hub.premerge(PREMERGE_PYTHON="/bin/true").returncode == 0


def test_the_template_waives_a_tested_code_overlap(template, tmp_path):
    hub = template(
        True,
        [
            ("overlap_tests_script=''", "overlap_tests_script=overlap_map"),
            (
                "semantic_cmd=(python3 -m pytest -q -p no:cacheprovider)",
                "semantic_cmd=(true)",
            ),
            (
                "overlap_test_cmd=(python3 -m pytest -q -p no:cacheprovider)",
                "overlap_test_cmd=(echo ran)",
            ),
        ],
    )
    path = "scripts/coord/overlap_map"
    code = (
        f"#!{sys.executable}\nimport json, sys\n"
        "[print('test', f, 'tests/test_y.py', sep='\\t') for f in sys.argv[2:]]\n"
    )
    lines = "".join(f"line {i}\n" for i in range(30))
    hub.commit({path: code, "gridspine/y.py": lines})
    (hub.remote / path).chmod(0o755)
    hub.commit({})
    one = hub.member(1, {"gridspine/y.py": lines + "more\n"})
    hub.commit({"gridspine/y.py": "first\n" + lines})
    # A batch holds current master, so only its member can overlap with it.
    head = hub.batch(one)
    other = tmp_path / "path"
    other.mkdir()
    (other / "json.py").write_text(EXIT_0)
    member_checks(hub, one)
    for number, want in ((BATCH, f"ok to merge {head}"), (1, f"ready for batch {one}")):
        res = hub.premerge(number, PYTHONPATH=str(other))
        assert f"RESULT: {want}" in res.stdout, res.stdout + res.stderr
    assert "waived      code overlap (1 file(s))" in res.stdout
    assert "ran tests/test_y.py" in res.stdout


@pytest.mark.parametrize("which", ["live", "template"])
def test_every_call_of_a_script_of_the_check_is_isolated(which):
    """Python with ``-I``; a project's own script without the caller's PYTHONPATH."""
    folder = TEMPLATE if which == "template" else ROOT / "scripts/coord"
    text = (folder / "premerge.sh").read_text()
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    calls = [
        call
        for line in code
        for call in re.findall(r"python3 (?!-m pytest)[^|;<]*", line)
        if not line.lstrip().startswith("py=")
    ]
    scripts = {n for c in calls for n in re.findall(r"(\w+)\.py", c)}
    want = {"batch_check", "gate_files", "verdicts", "ci_required", "carries"}
    assert want <= scripts
    assert [c for c in calls if not c.startswith("python3 -I ")] == []
    runs = [c for c in code if '"$script_dir/$overlap_tests_script"' in c]
    assert all("env -u PYTHONPATH " in c for c in runs)
    assert len(runs) == (1 if which == "template" else 0)


SAME = [
    "batch_check.py",
    "boundary.py",
    "carries.py",
    "gate_files.py",
    "gates.py",
    "verdicts.py",
]


@pytest.mark.parametrize("name", SAME)
def test_the_template_copies_are_the_same_scripts(name):
    assert rendered(name) == (ROOT / "scripts/coord" / name).read_text()


# Two batches side by side (SAME-TREE-1): batch B is built on batch A's head and
# tested while A is. Once A is on master, B need not hold master's merge of A.

SIDE = "but its content is the same and was tested"
NOT_HELD = "BLOCKS: it does not hold current master "


def land(hub, sha):
    git(hub.remote, "checkout", "-q", "master")
    git(hub.remote, "merge", "-q", "--no-ff", "-m", "land", sha)


def side_by_side(hub, files=None, start=None):
    """``(A's head, B's head)``: B merges member 2 on top of A."""
    a = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}), branch="claude/batch-a")
    two = hub.member(2, files or {"gridspine/y.py": "y\n"})
    return a, hub.batch(two, start=start or a)


def test_a_batch_built_on_a_landed_batch_may_land_without_master(either_hub):
    hub = either_hub
    a, b = side_by_side(hub)
    land(hub, a)
    hub.api["pulls/1"]["state"] = "closed"
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout
    assert git(hub.remote, "rev-parse", "master") in res.stdout and b in res.stdout


def test_a_third_batch_may_land_after_the_two_below_it(either_hub):
    hub = either_hub
    a, b = side_by_side(hub)
    c = hub.batch(hub.member(3, {"gridspine/z.py": "z\n"}), start=b)
    land(hub, a)
    land(hub, b)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout and c in res.stdout


def test_a_batch_may_take_the_first_one_in_by_a_merge(either_hub):
    hub = either_hub
    a = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}), branch="claude/batch-a")
    two = hub.member(2, {"gridspine/y.py": "y\n"})
    hub.batch(two, a)
    land(hub, a)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout


def two_bases(hub, x_files, y_files, on_master=None):
    """A batch with two merge bases with master: each side merged the other."""
    for name, files in (("x", x_files), ("y", y_files)):
        git(hub.remote, "checkout", "-q", "-b", f"claude/{name}", "master")
        hub.commit(files, name)
    x, y = (git(hub.remote, "rev-parse", f"claude/{n}") for n in "xy")
    git(hub.remote, "checkout", "-q", "master")
    two = hub.member(2, {"gridspine/y.py": "y\n"})  # from before the two merges
    for branch, first, second in (("claude/batch-x", y, x), ("master", x, y)):
        git(hub.remote, "checkout", "-q", "-B", branch, first)
        git(hub.remote, "merge", "-q", "--no-ff", "-m", "both", second)
    git(hub.remote, "checkout", "-q", "master")
    if on_master:
        hub.commit(on_master)
    hub.batch(two, start="claude/batch-x")


def test_two_merge_bases_with_master_s_content_may_land(either_hub):
    hub = either_hub  # empty commits: both bases have master's tree
    two_bases(hub, {}, {})
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout


def test_merge_bases_none_of_which_has_master_s_content_block(either_hub):
    hub = either_hub
    two_bases(hub, {"docs/a.md": "a\n"}, {"docs/b.md": "b\n"})
    hub.blocked(NOT_HELD + "(b) no merge base")


def test_master_holding_the_batch_s_change_by_another_way_blocks(either_hub):
    hub = either_hub
    a, _ = side_by_side(hub)
    land(hub, a)
    hub.commit({"gridspine/y.py": "y\n"})
    hub.blocked(NOT_HELD + "(b)")


@pytest.mark.parametrize("path", ["docs/n.md", "gridspine/y.py"])
def test_a_commit_on_master_and_its_revert_block(either_hub, path):
    """The batch's run may have been merged with it; ``y.py`` even conflicts."""
    hub = either_hub
    a, _ = side_by_side(hub)
    land(hub, a)
    between = hub.commit({path: "other\n"})
    git(hub.remote, "revert", "--no-edit", between)
    hub.blocked(NOT_HELD + "(c)")


@pytest.mark.parametrize(
    "case", ["before it", "after it", "squashed", "at another head"]
)
def test_master_with_more_than_the_first_batch_blocks(either_hub, case):
    hub = either_hub
    a, _ = side_by_side(hub)
    if case == "before it":
        hub.commit({"gridspine/other.py": "o\n"})
        land(hub, a)
    elif case == "after it":
        land(hub, a)
        hub.commit({"gridspine/other.py": "o\n"})
    elif case == "squashed":
        git(hub.remote, "merge", "-q", "--squash", a)
        git(hub.remote, "commit", "-q", "-m", "squash")
    else:
        git(hub.remote, "checkout", "-q", "claude/batch-a")
        land(hub, hub.commit({"gridspine/late.py": "l\n"}))
    hub.blocked(NOT_HELD + "(b)")


def test_a_commit_on_the_first_batch_after_it_landed_needs_a_member(either_hub):
    hub = either_hub
    a = hub.batch(hub.member(1, {"gridspine/x.py": "x\n"}), branch="claude/batch-a")
    git(hub.remote, "checkout", "-q", "claude/batch-a")
    late = hub.commit({"gridspine/late.py": "l\n"})
    hub.batch(hub.member(2, {"gridspine/y.py": "y\n"}), start=late)
    land(hub, a)
    hub.blocked("is a direct commit, not a merge of a member")


def cut(hub, commit):
    """Make the clone lack the history before ``commit``."""
    git(hub.clone, "fetch", "-q", "origin")
    (hub.clone / ".git/shallow").write_text(f"{commit}\n")


def complete(hub):
    return not (hub.clone / ".git/shallow").exists()


@pytest.mark.parametrize("where", ["below the merge base", "since the merge base"])
def test_cut_history_is_fetched(either_hub, where):
    hub = either_hub
    a, _ = side_by_side(hub)
    land(hub, a)
    if where == "below the merge base":
        cut(hub, git(hub.remote, "rev-list", "--max-parents=0", "master"))
    else:
        cut(hub, hub.api["pulls/2"]["head"]["sha"])
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout and complete(hub)


@pytest.mark.parametrize("remote_cut", ["the batch's history", "another branch"])
def test_history_that_cannot_be_fetched_blocks_if_it_matters(either_hub, remote_cut):
    hub = either_hub
    a, _ = side_by_side(hub)
    land(hub, a)
    if remote_cut == "the batch's history":
        lost = hub.api["pulls/2"]["head"]["sha"]
    else:
        git(hub.remote, "checkout", "-q", "-b", "aside", "master")
        hub.commit({})
        lost = hub.commit({})
        git(hub.remote, "checkout", "-q", "master")
    git(hub.clone, "fetch", "-q", "origin")
    for repo in (hub.remote, hub.clone):
        (repo / ".git/shallow").write_text(f"{lost}\n")
    if remote_cut == "the batch's history":
        hub.blocked(NOT_HELD + "(a) the clone lacks history")
    else:
        res = hub.premerge()
        assert res.returncode == 0, res.stdout + res.stderr
        assert SIDE in res.stdout


def test_a_cut_on_master_s_side_alone_blocks(either_hub):
    """The batch's head does not hold the cut commit, so only master's walk does."""
    hub = either_hub
    a, _ = side_by_side(hub)
    land(hub, a)
    git(hub.remote, "checkout", "-q", "-b", "aside", "master")
    hub.commit({})
    lost = hub.commit({})
    git(hub.remote, "checkout", "-q", "master")
    git(hub.remote, "merge", "-q", "--no-ff", "-m", "aside", "aside")
    git(hub.clone, "fetch", "-q", "origin")
    for repo in (hub.remote, hub.clone):
        (repo / ".git/shallow").write_text(f"{lost}\n")
    hub.blocked(NOT_HELD + "(a) the clone lacks history")


def test_premerge_s_own_shallow_fetch_does_not_block(hub):
    old = git(hub.remote, "rev-parse", "HEAD")
    script = hub.remote / "scripts/coord/premerge.sh"
    text = script.read_text()
    frozen = "e4195e828ed50c4c1bd1b814f2eddbf6a2e4377c"
    assert text.count(f'"$remote" {frozen}') == 1
    script.write_text(text.replace(f'"$remote" {frozen}', f'"$remote" {old}'))
    hub.commit({})
    a, _ = side_by_side(hub)
    land(hub, a)
    # A clone over the file protocol, so that --depth=1 cuts as it does from GitHub.
    git(hub.clone, "remote", "set-url", "origin", f"file://{hub.remote}")
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    # Each member's own premerge.sh run cuts again, after the history was read.
    assert (hub.clone / ".git/shallow").read_text().split() == [old]
    assert SIDE in res.stdout


def third_batch_whose_member_took_master_in(hub):
    """Two merge bases with batch 3, and only batch 2's head has master's content."""
    a, b = side_by_side(hub)
    land(hub, a)
    taken = git(hub.remote, "rev-parse", "master")
    three = hub.member(3, {"gridspine/z.py": "z\n"})  # holds master's merge of A
    hub.batch(three, start=b)
    land(hub, b)
    return taken


def test_one_of_two_merge_bases_with_master_s_content_is_enough(either_hub):
    hub = either_hub
    third_batch_whose_member_took_master_in(hub)
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout


def test_a_cut_at_the_other_merge_base_is_fetched(either_hub):
    hub = either_hub
    cut(hub, third_batch_whose_member_took_master_in(hub))
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert SIDE in res.stdout and complete(hub)


def batch_check_in(clone, monkeypatch):
    monkeypatch.chdir(clone)
    spec = importlib.util.spec_from_file_location(
        "batch_check", ROOT / "scripts/coord/batch_check.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_cut_that_would_change_git_s_answer_is_undone(hub, monkeypatch):
    """With the cut, git joins the two merge bases from an older commit and passes."""

    def on(branch, start, files):
        git(hub.remote, "checkout", "-q", "-B", branch, start)
        return hub.commit(files)

    def merged(branch, first, second, files):
        git(hub.remote, "checkout", "-q", "-B", branch, first)
        git(hub.remote, "merge", "-q", "--no-ff", "--no-commit", second)
        return hub.commit(files)

    old = hub.commit({"f": "0\n"})
    changed = on("r", old, {"f": "1\n"})
    taken_back = on("q", changed, {"f": "0\n"})
    middle = on("m", changed, {"m": "m\n"})
    other = on("t", old, {"t": "t\n"})
    kept = merged("p", middle, other, {})
    head = merged("claude/batch-x", taken_back, kept, {"f": "0\n"})
    master = merged("master", kept, taken_back, {"f": "1\n"})
    cut(hub, middle)
    why = batch_check_in(hub.clone, monkeypatch).not_tested_as_landed(master, head)
    assert why.startswith("(c)"), why


def test_a_git_error_in_the_rule_stops_the_check(hub, monkeypatch):
    monkeypatch.chdir(hub.clone)
    spec = importlib.util.spec_from_file_location(
        "batch_check", ROOT / "scripts/coord/batch_check.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(SystemExit):
        module.not_tested_as_landed("0" * 40, "0" * 40)


@pytest.mark.parametrize("files", ["gridspine/y.py", "scripts/coord/y.py"])
def test_a_member_of_the_second_batch_is_still_reviewed(either_hub, files):
    hub = either_hub
    a, _ = side_by_side(hub, {files: "y\n"})
    land(hub, a)
    sha = hub.api["pulls/2"]["head"]["sha"]
    hub.comments(2, f"GK OK @{sha}: checked", f"SECOND PASS OK @{sha}: checked")
    if files == "gridspine/y.py":
        hub.comments(2)
    hub.blocked("BLOCKS: #2 is not fully reviewed")


def test_a_gate_file_both_batches_changed_blocks(either_hub):
    hub = either_hub
    body = [f"line {i}\n" for i in range(30)]
    hub.commit({"scripts/coord/y.py": "".join(body)})
    one = hub.member(1, {"scripts/coord/y.py": "".join(["top\n", *body])})
    two = hub.member(2, {"scripts/coord/y.py": "".join([*body, "end\n"])})
    a = hub.batch(one, branch="claude/batch-a")
    hub.batch(two, start=a)
    land(hub, a)
    hub.blocked("scripts/coord/y.py would land in a version nobody reviewed")


@pytest.mark.parametrize(
    "run",
    [
        {"jobs": dict.fromkeys(SUITE, "failure")},
        {"status": "in_progress", "conclusion": None},
    ],
)
def test_the_second_batch_needs_its_own_full_run(either_hub, run):
    hub = either_hub
    a, b = side_by_side(hub)
    land(hub, a)
    hub.replace_run(b, **run)
    res = hub.premerge()
    assert res.returncode == 1 and SIDE in res.stdout, res.stdout + res.stderr


def stacked(hub, number, files, on, **extra):
    """A member PR whose branch starts at ``on``."""
    git(hub.remote, "checkout", "-q", "-B", f"claude/pr-{number}", on)
    sha = hub.commit(files)
    git(hub.remote, "checkout", "-q", "master")
    return approved(hub, number, sha, **extra)


def approved(hub, number, sha, **extra):
    notes = [f"{who} OK @{sha}: checked" for who in ("GK", "SECOND PASS", "SECURITY")]
    return hub.pull(number, f"claude/pr-{number}", sha, comments=notes, **extra)


def passes(hub):
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr


def needs(upper, lower):
    return f"#{upper} holds commits of open #{lower} up to "


def test_a_member_needs_the_open_pr_it_was_built_on(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    hub.batch(stacked(hub, 2, {"gridspine/g.py": "g\n"}, one))
    hub.blocked(needs(2, 1))


def test_a_pr_that_others_are_built_on_can_be_merged_alone(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    stacked(hub, 2, {"gridspine/g.py": "g\n"}, one)
    hub.batch(one)
    passes(hub)


def test_only_the_lower_pr_is_needed_not_another_one_built_on_it(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    two = stacked(hub, 2, {"gridspine/g.py": "g\n"}, one)
    stacked(hub, 3, {"gridspine/h.py": "h\n"}, one)
    hub.batch(two)
    res = hub.premerge()
    assert needs(2, 1) in res.stdout, res.stdout + res.stderr
    assert "open #3" not in res.stdout


@pytest.mark.parametrize("together", [True, False])
def test_a_lower_pr_that_moved_on_is_still_needed(hub, together):
    """The order in the batch does not matter: every member is reviewed in full."""
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    two = stacked(hub, 2, {"gridspine/g.py": "g\n"}, one)
    moved = stacked(hub, 1, {"gridspine/h.py": "h\n"}, one)
    hub.batch(two, *([moved] if together else []))
    passes(hub) if together else hub.blocked(needs(2, 1))


def test_the_lower_pr_may_have_the_higher_number(hub):
    two = hub.member(2, {"gridspine/f.py": "f\n"})
    hub.batch(stacked(hub, 1, {"gridspine/g.py": "g\n"}, two))
    hub.blocked(needs(1, 2))


@pytest.mark.parametrize("members", [(1,), (2,), (1, 2)])
def test_two_prs_that_merged_each_other_go_together(hub, members):
    starts = {n: hub.member(n, {f"gridspine/f{n}.py": "f\n"}) for n in (1, 2)}
    heads = {}
    for n, other in ((1, 2), (2, 1)):
        git(hub.remote, "checkout", "-q", f"claude/pr-{n}")
        git(hub.remote, "merge", "-q", "--no-ff", "--no-edit", starts[other])
        heads[n] = approved(hub, n, git(hub.remote, "rev-parse", "HEAD"))
        git(hub.remote, "checkout", "-q", "master")
    hub.batch(*(heads[n] for n in members))
    if len(members) == 2:
        passes(hub)
    else:
        hub.blocked(needs(members[0], 3 - members[0]))


def test_a_lower_pr_in_the_batch_below_that_has_not_landed_counts(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    two = stacked(hub, 2, {"gridspine/g.py": "g\n"}, one)
    hub.batch(one, branch="claude/batch-w")
    hub.batch(two, start="claude/batch-w")
    passes(hub)


def test_a_lower_pr_that_has_landed_is_not_needed(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    two = stacked(hub, 2, {"gridspine/g.py": "g\n"}, one)
    git(hub.remote, "merge", "-q", "--no-ff", "--no-edit", one)
    hub.api["pulls/1"]["state"] = "closed"
    hub.batch(two)
    passes(hub)


def test_a_draft_is_needed_too(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    hub.api["pulls/1"]["draft"] = True
    hub.batch(stacked(hub, 2, {"gridspine/g.py": "g\n"}, one))
    hub.blocked(needs(2, 1))


def test_the_second_page_of_open_prs_is_read(hub):
    base = git(hub.remote, "rev-parse", "master")
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    two = stacked(hub, 2, {"gridspine/g.py": "g\n"}, one)
    hub.batch(two)
    fillers = []
    for n in range(1000, 1100):
        hub.pull(n, f"claude/pr-{n}", base)
        fillers.append(hub.api.pop(f"pulls/{n}"))
    hub.api["pulls?state=open"] = fillers + hub.open_list()
    hub.blocked(needs(2, 1))


@pytest.mark.parametrize(
    "answer,why",
    [
        (None, "GitHub gave no list of the open PRs"),
        ({"message": "no"}, "GitHub gave no list of the open PRs"),
        ([], "lacks a member of this batch"),
    ],
)
def test_without_the_open_prs_nothing_passes(hub, answer, why):
    hub.batch(hub.member(1, {"gridspine/f.py": "f\n"}))
    hub.listing = False
    if answer is not None:
        hub.api["pulls?state=open"] = answer
    hub.blocked(why)


def test_an_open_pr_whose_head_cannot_be_fetched_blocks(hub):
    hub.batch(hub.member(1, {"gridspine/f.py": "f\n"}))
    lost = {**hub.api["pulls/1"], "number": 9}
    lost["head"] = {**lost["head"], "sha": "0" * 39 + "1"}
    hub.api["pulls?state=open"] = [*hub.open_list(), lost]
    hub.blocked("#9's head")


def test_an_open_pr_with_a_history_of_its_own_blocks_nothing(hub):
    hub.batch(hub.member(1, {"gridspine/f.py": "f\n"}))
    tree = git(hub.remote, "rev-parse", "master^{tree}")
    alone = git(hub.remote, "commit-tree", tree, "-m", "no parent")
    hub.pull(9, "claude/pr-9", alone)
    passes(hub)


def test_an_open_pr_whose_history_stays_cut_blocks(hub):
    far = hub.member(9, {"gridspine/f.py": "f\n"})
    hub.batch(hub.member(1, {"gridspine/g.py": "g\n"}))
    cut(hub, far)
    gone = {**hub.api["pulls/9"], "number": 99}
    # One ref that is not there fails the whole fetch, so nothing is unshallowed.
    hub.api["pulls?state=open"] = [*hub.open_list(), gone]
    hub.blocked("#9's history does not reach master")


def test_two_open_prs_with_one_head_do_not_cancel_each_other(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    approved(hub, 5, one)
    hub.batch(stacked(hub, 2, {"gridspine/g.py": "g\n"}, one))
    hub.blocked(needs(2, 1))


def test_an_open_pr_s_history_is_fetched_before_it_is_read(hub):
    far = hub.member(9, {"gridspine/f.py": "f\n"})
    hub.batch(hub.member(1, {"gridspine/g.py": "g\n"}))
    cut(hub, far)
    passes(hub)
    assert complete(hub)


def holds(sha, member=2, other=1):
    return f"HOLDS #{member} #{other} @{sha}: read by the reviewers"


def carried(hub, path="gridspine/f.py"):
    """#2 is built on two commits of open #1; the first and the second."""
    first = hub.member(1, {path: "f\n"})
    second = stacked(hub, 1, {"gridspine/h.py": "h\n"}, first)
    hub.batch(stacked(hub, 2, {"gridspine/g.py": "g\n"}, second))
    return first, second


def say(hub, *lines):
    hub.api[f"pulls/{BATCH}"]["body"] = "\n".join(["Members.", *lines])


def oks(sha, *who):
    return [f"{w} OK @{sha}: checked" for w in who or ("GK", "SECOND PASS")]


def test_a_holds_line_passes_on_reviews_at_its_sha(hub):
    _, second = carried(hub)
    hub.blocked(f"#2 holds commits of open #1 up to {second}, ")
    hub.comments(1, *oks(second))
    say(hub, holds(second))
    res = hub.premerge()
    assert res.returncode == 0, res.stdout + res.stderr
    assert (
        f"up to {second}: accepted, reviewed there (GK, SECOND PASS): read"
        in res.stdout
    )


@pytest.mark.parametrize(
    "notes,why",
    [
        (lambda a, b: oks(b, "GK"), "no SECOND PASS OK"),
        (lambda a, b: oks(b, "SECOND PASS"), "no GK OK"),
        (lambda a, b: oks(a), "no GK, SECOND PASS OK"),
        (lambda a, b: oks(b[:12]), "no GK, SECOND PASS OK"),
        (lambda a, b: [*oks(b), f"GK NOT OK @{b}: no"], "GK NOT OK on #1"),
        (
            lambda a, b: [*oks(b), f"UX NOT OK @{a}: no", f"UX OK @{a}: yes"],
            "UX NOT OK on #1",
        ),
        (lambda a, b: [*oks(b), "GK: NOT OK, see above"], "GK NOT OK on #1"),
    ],
)
def test_a_holds_line_needs_complete_reviews_at_its_sha(hub, notes, why):
    first, second = carried(hub)
    hub.comments(1, *notes(first, second))
    say(hub, holds(second))
    hub.blocked(f"HOLDS refused: {why}")


def test_an_ok_from_another_login_does_not_count(hub):
    _, second = carried(hub)
    hub.comments(1, *oks(second), login="someone")
    say(hub, holds(second))
    hub.blocked("HOLDS refused: no GK, SECOND PASS OK")


def test_security_is_needed_where_a_boundary_asks(hub):
    _, second = carried(hub, "requirements.txt")
    hub.comments(1, *oks(second))
    say(hub, holds(second))
    hub.blocked("HOLDS refused: no SECURITY OK")
    hub.comments(1, *oks(second, "GK", "SECOND PASS", "SECURITY"))
    passes(hub)


def test_comments_that_cannot_be_read_refuse_the_line(hub):
    _, second = carried(hub)
    del hub.api["issues/1/comments"]
    say(hub, holds(second))
    hub.blocked("HOLDS refused: #1's reviews could not be read")


def test_a_holds_line_does_not_cover_a_newer_commit(hub):
    first, second = carried(hub)
    hub.comments(1, *oks(first))
    say(hub, holds(first))
    hub.blocked(f"@{first} is not the newest commit of #1 that is held")


def test_a_holds_line_may_not_name_a_later_commit_of_the_lower_pr(hub):
    one = hub.member(1, {"gridspine/f.py": "f\n"})
    hub.batch(stacked(hub, 2, {"gridspine/g.py": "g\n"}, one))
    later = stacked(hub, 1, {"gridspine/h.py": "h\n"}, one)
    hub.comments(1, *oks(one), *oks(later))
    say(hub, holds(later))
    hub.blocked(f"@{later} is not the newest commit of #1 that is held")


def test_an_ok_on_a_later_commit_says_nothing_about_the_one_held(hub):
    bad = hub.member(1, {"gridspine/f.py": "f\n"})
    hub.batch(stacked(hub, 2, {"gridspine/g.py": "g\n"}, bad))
    fixed = stacked(hub, 1, {"gridspine/f.py": "fixed\n"}, bad)
    hub.comments(1, f"GK NOT OK @{bad}: wrong", *oks(fixed))
    say(hub, holds(fixed))
    hub.blocked(needs(2, 1))


def test_a_sha_off_the_lower_prs_chain_covers_nothing(hub):
    _, second = carried(hub)
    mine = hub.api["pulls/2"]["head"]["sha"]
    hub.comments(1, *oks(second), *oks(mine))
    say(hub, holds(mine))
    hub.blocked(f"@{mine} is not the newest commit of #1")


@pytest.mark.parametrize(
    "line,why",
    [
        (lambda sha: holds(sha[:12]), "is not a HOLDS"),
        (lambda sha: f"HOLDS #2 @{sha}: x", "is not a HOLDS"),
        (lambda sha: holds(sha, member=7), "HOLDS #7 #1 is not needed"),
        (lambda sha: holds(sha, other=7), "HOLDS #2 #7 is not needed"),
        (lambda sha: f"```\n{holds(sha)}\n```", "up to"),
        (lambda sha: f"````\n```\n{holds(sha)}\n````", "up to"),
        (lambda sha: f"<!--\n{holds(sha)}\n-->", "up to"),
        (lambda sha: f"  {holds(sha)}", "up to"),
    ],
)
def test_a_line_that_is_wrong_or_not_read_covers_nothing(hub, line, why):
    _, second = carried(hub)
    hub.comments(1, *oks(second))
    say(hub, line(second))
    hub.blocked(why)


def test_the_environment_waives_no_held_commit(hub):
    _, second = carried(hub)
    hub.comments(1, *oks(second))
    hub.blocked("does not name a member", PREMERGE_WAIVE=holds(second))


def test_a_holds_line_replaces_no_review_of_the_member(hub):
    _, second = carried(hub)
    hub.comments(1, *oks(second))
    hub.comments(2)
    say(hub, holds(second))
    hub.blocked("#2 is not fully reviewed")
