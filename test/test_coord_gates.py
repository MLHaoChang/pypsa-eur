# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""What a PR still needs: the cases the coordinator got wrong by hand on 2026-12-22."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "coord"))

import pytest  # noqa: E402
from carries import closed  # noqa: E402
from gate_files import is_gate_file  # noqa: E402
from gates import (  # noqa: E402
    UNTESTED,
    carried,
    ci_state,
    fetch_targets,
    names,
    needs,
    notes,
    review_states,
    waiting,
)
from verdicts import verdicts  # noqa: E402

HEAD = "a" * 40
OLD = "b" * 40
ENGINE = ["gridspine/x.py"]
ALL_OK = {"GK": "ok", "SECOND PASS": "ok", "SECURITY": "ok", "UX": "ok", "FINANCE": "-"}
GREEN = [
    ("completed", "success", n)
    for n in (
        "Changes",
        "GUI backend",
        "GUI backend shard 1/1",
        "GUI backend pilot gate and QA drivers",
        "GUI frontend",
    )
]


def test_missing_second_pass_is_named():
    left = needs(ENGINE, {**ALL_OK, "SECOND PASS": "-"}, "ok")
    assert left == ["SECOND PASS: first review"]


def test_security_ok_on_an_older_head_needs_a_re_check():
    states = review_states([("SECURITY", "OK", OLD)], HEAD)
    assert states["SECURITY"] == "old ok"
    assert "SECURITY: re-check this head" in needs(ENGINE, states, "ok")


def test_a_push_after_a_not_ok_puts_the_reviewer_up():
    states = review_states([("GK", "NOT OK", OLD)], HEAD)
    assert "GK: re-check this head" in needs(ENGINE, states, "ok")


def test_last_verdict_counts():
    first_ok = [("GK", "OK", HEAD), ("GK", "NOT OK", HEAD)]
    assert review_states(first_ok, HEAD)["GK"] == "NOT OK"
    assert review_states(first_ok[::-1], HEAD)["GK"] == "ok"


def test_code_without_a_security_verdict_is_never_ready():
    left = needs(ENGINE, {**ALL_OK, "SECURITY": "-"}, "ok")
    assert left == [
        "SECURITY: not named by the rule; ask by hand if it is at a trust boundary"
    ]


def test_screens_need_ux_and_tests_need_the_gatekeeper():
    none = review_states([], HEAD)
    screen = needs(["pypsa-gui/frontend/src/App.tsx"], none, "ok")
    assert "UX: first review" in screen and "GK: first review" in screen
    for path in (  # owner decision TEST-REVIEW-1
        "pypsa-gui/frontend/src/App.test.tsx",
        "pypsa-gui/backend/tests/data/a.json",
        "test/test_x.py",
        "tests/gridspine/x.py",
        "pixi.lock",
    ):
        want = ["GK: first review"]
        if path == "pixi.lock":  # its contents decide the rest
            want.append("SECURITY: needed if test settings or package sources changed")
        assert needs([path], none, "ok") == want
        assert needs(["docs/a.md", path], none, "ok") == want


@pytest.mark.parametrize(
    "path", ["docs/a/test_x.md", "doc/test/a.md", ".scratch/a/shot.png", "README.md"]
)
def test_notes_need_no_review(path):
    assert needs([path], review_states([], HEAD), "ok") == []


def test_a_not_ok_blocks_a_docs_pr_too():
    states = review_states([("GK", "NOT OK", HEAD)], HEAD)
    assert needs(["docs/a.md"], states, "ok") == ["GK: builder fixes"]


def test_a_renamed_file_counts_under_both_names():
    rows = [
        {"filename": "docs/a.sh", "previous_filename": "scripts/coord/a.sh"},
        {"filename": "docs/b.md"},
    ]
    assert names(rows) == ["docs/a.sh", "scripts/coord/a.sh", "docs/b.md"]


def test_ci():
    def ci(*rows):
        return ci_state([(*row, i) for i, row in enumerate(rows)])

    assert ci(*GREEN) == "ok"
    assert ci() == "running"
    assert ci(GREEN[0]) == "running"  # later stages not created yet
    assert ci(*GREEN, ("in_progress", None, "Lint")) == "running"
    unrun = [
        ("completed", "skipped", n) if "shard" in n else (a, b, n) for a, b, n in GREEN
    ]
    assert ci(*unrun) == "running"  # a green name whose shards were skipped
    red = ("completed", "failure", "Lint")
    assert ci(*GREEN, red) == "failed: Lint"
    assert ci(*GREEN, red, ("completed", "success", "Lint")) == "ok"
    assert ci(*GREEN, ("completed", "neutral", "Lint")) == "failed: Lint"  # as premerge


def test_the_newest_run_of_a_check_counts_in_any_order():
    rows = [(*row, i) for i, row in enumerate(GREEN)]
    red, ok = ("completed", "failure", "Lint", 98), ("completed", "success", "Lint", 99)
    assert ci_state([ok, *rows, red]) == "ok"


def test_verdicts_reads_all_four_reviews():
    lines = ["GK OK", "UX NOT OK", "SECOND PASS OK", "SECURITY NOT OK"]
    comments = [json.dumps({"login": "x", "body": f"{t} @{HEAD}: y"}) for t in lines]
    assert [f"{w} {v}" for w, v, _ in verdicts(comments, ["X"])] == lines
    assert list(verdicts(comments, ["someone-else"])) == []


def test_a_not_ok_that_does_not_parse_puts_the_reviewer_up():
    comments = [json.dumps({"login": "x", "body": "## SECURITY NOT OK"})]
    states = review_states(verdicts(comments, ["x"]), HEAD)
    assert states["SECURITY"] == "old NOT OK"


def kind(line):
    """The reviewer of the only NOT OK that ``verdicts`` reads in the comment, or None."""
    comments = [json.dumps({"login": "x", "body": line})]
    rows = [r for r in verdicts(comments, ["x"]) if r[1] == "NOT OK"]
    assert len(rows) < 2
    return rows[0][0] if rows else None


def test_a_finance_ok_clears_its_not_ok_and_says_which_head_it_is_for():
    no, old, now = (
        ("FINANCE", *v) for v in (("NOT OK", HEAD), ("OK", OLD), ("OK", HEAD))
    )
    left = [
        (needs(["docs/n.md"], s, "ok"), notes(s, m))
        for m in ([no], [no, old], [no, now], [old, no], [])
        for s in [review_states(m, HEAD)]
    ]
    why = ["FINANCE: builder fixes"]
    remark = [f"FINANCE OK is for @{OLD}, not the current head"]
    assert left == [(why, []), ([], remark), ([], []), (why, []), ([], [])]
    carried = review_states([old], HEAD) | {"FINANCE": "carried ok"}
    assert notes(carried, [old]) == remark


@pytest.mark.parametrize(
    "line, who",
    [
        (f"\u274c SECURITY NOT OK @{HEAD}", "SECURITY"),
        (f"[SECURITY NOT OK @{HEAD}](link)", "SECURITY"),
        ("1. GK NOT OK", "GK"),
        ("SECOND-PASS NOT OK", "SECOND PASS"),
        ("second  pass: not ok", "SECOND PASS"),
        ("Gatekeeper NOT OK", "GK"),
        ("Verdict: SECURITY NOT OK", "SECURITY"),
        ("NOT OK (GK)", "GK"),
        (f"NOT OK @{HEAD} (SECURITY)", "SECURITY"),
        ("not ok from ux", "UX"),
        ("NOT OK by the gatekeeper", "GK"),
        ("Gatekeeper review, GK: this is NOT OK", "GK"),
        ("Result of the UX review: NOT OK", "UX"),
        ("Result: NOT-OK for UX", "UX"),
        ("Re-check by SECURITY: NOT OK", "SECURITY"),
        (f"FINANCE NOT OK, on the figures @{HEAD}", "FINANCE"),
        ("Result: NOT OK", "?"),
        ("My NOT OK (UX, SECURITY) stays", "?"),
        ("Reviewed: **NOT** OK", "?"),
        (f"1. Re GK NOT OK @{HEAD}: fixed", None),
        ("RE: the NOT OK is fixed", None),
        (f"GK OK @{HEAD}: the UX NOT OK is met", None),
        ("GK OK: the UX NOT OK is met", None),
        ("All OK now, the NOT OK is met", None),
        ("UX copy is not okay yet", None),
        ("This is not ok yet", None),
        ("Fixed.\n\nSECURITY NOT OK was on the old head", None),
    ],
)
def test_whose_not_ok_a_first_line_is(line, who):
    assert kind(line) == who


def test_a_not_ok_of_no_single_reviewer_stays_until_it_is_edited():
    lines = ["Result: NOT OK", *(f"{who} OK @{HEAD}: fine" for who in ALL_OK)]
    comments = [json.dumps({"login": "x", "body": line}) for line in lines]
    states = review_states(verdicts(comments, ["x"]), HEAD)
    assert needs(ENGINE, states, "ok") == ["unreadable NOT OK: edit that comment"]


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/test.yaml",
        ".github/scripts/doc_size_guard.py",
        "scripts/coord/premerge.sh",
        "scripts/coord/test_x.py",
        ".claude/settings.json",
        ".claude/hooks/pre-compact.sh",
        "templates/agent-coordination/files/scripts/coord/premerge.sh",
        "templates/agent-coordination/files/dot-github/workflows/a.yaml",
        "templates/agent-coordination/files/dot-claude/settings.json",
        "templates/agent-coordination/files/dot-github/scripts/x.py",
    ],
)
def test_a_gate_file_needs_the_gatekeeper_and_security(path):
    states = review_states([], HEAD)
    want = [f"{who}: first review" for who in ("GK", "SECOND PASS", "SECURITY")]
    assert needs([path], states, "ok") == want


@pytest.mark.parametrize(
    "path",
    [
        "pixi.toml",
        "pyproject.toml",
        "pypsa-gui/frontend/package.json",
        "pypsa-gui/frontend/package-lock.json",
    ],
)
def test_a_file_whose_contents_decide_is_never_silent(path):
    none = review_states([], HEAD)
    want = "SECURITY: needed if test settings or package sources changed"
    assert want in needs([path], none, "ok")


def test_a_gate_file_already_asks_for_what_a_toml_file_might():
    left = needs(
        ["scripts/coord/test_x.py", "pixi.toml"], review_states([], HEAD), "ok"
    )
    want = [f"{who}: first review" for who in ("GK", "SECOND PASS", "SECURITY")]
    assert left == want


def test_the_scripts_ci_runs_by_name_are_gate_files():
    """The journeys and the checks, apart from the one that only writes their input."""
    text = (ROOT / ".github/workflows/test.yaml").read_text()
    run = re.findall(r"\b(node|python3?) ([\w./-]+\.(?:mjs|py))", text)
    paths = {
        f"pypsa-gui/frontend/{path}" if tool == "node" else path for tool, path in run
    } - {"pypsa-gui/backend/scripts/dump_ui_tool_schemas.py"}
    assert len(paths) > 10 and all((ROOT / path).is_file() for path in paths)
    assert [path for path in sorted(paths) if not is_gate_file(path)] == []


def test_the_scripts_the_test_tasks_run_are_gate_files():
    tasks = tomllib.loads((ROOT / "pixi.toml").read_text())["feature"]["test"]["tasks"]
    text = json.dumps([tasks[t] for t in ("gui-pilot-evaluation", "gui-qa-drivers")])
    names = set(re.findall(r"\w+\.py", text))
    assert names == {"run_pilot_evaluation.py", "run_qa_drivers.py"}
    for name in names:
        (path,) = (ROOT / "pypsa-gui/backend").glob(f"t*/{name}")
        assert is_gate_file(path.relative_to(ROOT).as_posix())


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, name, text):
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", name)
    return git(repo, "rev-parse", "HEAD")


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize(
    "second, files, word",
    [
        (".scratch/a.md", ["gridspine/x.py"], "carried ok"),
        ("b.py", ["gridspine/x.py"], "old ok"),
        (".scratch/a.md", ["scripts/coord/x.sh"], "old ok"),
        (".scratch/a.md", ["pixi.toml"], "old ok"),  # premerge.sh reads its contents
    ],
    ids=["notes", "code", "gate-file", "partly-gate-file"],
)
def test_an_old_ok_that_carries_is_fetched_and_named(
    tmp_path, monkeypatch, second, files, word
):
    remote, clone = tmp_path / "remote", tmp_path / "clone"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "master")
    git(remote, "config", "user.email", "t@example.com")
    git(remote, "config", "user.name", "t")
    commit(remote, "a.py", "a\n")
    git(tmp_path, "clone", "-q", str(remote), str(clone))
    git(remote, "checkout", "-q", "-b", "pr")
    old = commit(remote, "gridspine/x.py", "x\n")
    head = commit(remote, second, "n\n")
    git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "master")
    monkeypatch.chdir(clone)
    fetch_targets.cache_clear()
    markers = [("GK", "OK", old[:12])]
    states = review_states(markers, head)
    assert carried(states, markers, files, 7, head, "claude/x", "master")["GK"] == word


def fake_github(tmp_path, monkeypatch, closed_tip):
    """``gh`` knows no batch PR, or one that was closed at ``closed_tip``."""
    head = {"ref": "claude/batch-a", "sha": closed_tip}
    head["repo"] = {"full_name": "MLHaoChang/pypsa-eur"}
    prs = [{"state": "closed", "merged_at": None, "head": head}] if closed_tip else []
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text(
        f"#!{sys.executable} -I\nimport sys\n"
        "assert sys.argv[4] == 'repos/MLHaoChang/pypsa-eur/pulls', sys.argv\n"
        f"print({json.dumps(prs)!r})\n"
    )
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{gh.parent}:{os.environ['PATH']}")
    closed.cache_clear()


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize(
    "then, branch, word, wait",
    [
        ("nothing", "claude/x", "carried ok", "waits"),
        ("fixed and approved", "claude/x", "ok", "waits"),
        ("nothing", "claude/batch-top", "old ok", None),
        ("landed", "claude/x", "carried ok", None),
        ("rebuilt", "claude/x", "carried ok", "waits"),
        ("deleted", "claude/x", "old ok", "check"),
        ("in a batch with the PR", "claude/x", "old ok", "check"),
        ("closed", "claude/x", "old ok", "held"),
    ],
)
def test_a_merged_batch_holds_the_head(tmp_path, monkeypatch, then, branch, word, wait):
    remote, clone = tmp_path / "remote", tmp_path / "clone"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "master")
    git(remote, "config", "user.email", "t@example.com")
    git(remote, "config", "user.name", "t")
    commit(remote, "a.py", "a\n")
    git(tmp_path, "clone", "-q", str(remote), str(clone))
    git(remote, "checkout", "-q", "-b", "claude/batch-a")
    commit(remote, "other.py", "o\n")
    git(remote, "checkout", "-q", "-b", "pr", "master")
    old = commit(remote, "gridspine/x.py", "x\n")
    git(
        remote, "merge", "-q", "--no-ff", "-m", "merge claude/batch-a", "claude/batch-a"
    )
    if then == "fixed and approved":
        old = commit(remote, "gridspine/x.py", "fixed\n")
    head = git(remote, "rev-parse", "HEAD")
    git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "master")
    if then == "landed":
        git(remote, "merge", "-q", "--no-ff", "-m", "land", "claude/batch-a")
    elif then == "rebuilt":  # without the member, under a new name, and landed
        git(remote, "checkout", "-q", "-b", "claude/batch-a2")
        commit(remote, "kept.py", "k\n")
        git(remote, "checkout", "-q", "master")
        git(remote, "merge", "-q", "--no-ff", "-m", "land", "claude/batch-a2")
    elif then in ("deleted", "in a batch with the PR"):
        git(remote, "branch", "-q", "-D", "claude/batch-a")
        if then != "deleted":
            git(remote, "branch", "claude/batch-7", head)
    tip = git(remote, "rev-parse", "claude/batch-a") if then == "closed" else None
    fake_github(tmp_path, monkeypatch, tip)
    monkeypatch.chdir(clone)
    fetch_targets.cache_clear()
    markers = [("GK", "OK", old[:12])]
    states = review_states(markers, head)
    assert carried(states, markers, ENGINE, 7, head, branch, "master")["GK"] == word
    lines = waiting(7, head, branch, "master")
    if wait == "waits":
        assert lines == ["waits for batch claude/batch-a to land"]
    elif wait == "held":
        assert lines == ["holds commits of batch claude/batch-a, which was closed"]
    elif wait == "check":
        assert len(lines) == 1 and "it names claude/batch-a" in lines[0]
    else:
        assert lines == []


def test_a_wait_that_git_cannot_read_is_listed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no repository here
    fetch_targets.cache_clear()
    assert waiting(7, HEAD, "claude/x", "master") == ["batch wait not checked"]
    fetch_targets.cache_clear()


def runs(*rows):
    """Check runs from (conclusion, name), with growing ids."""
    return [("completed", c, n, i) for i, (c, n) in enumerate(rows, 1)]


LABELLED = [("skipped", n) for n in ("Changes", "GUI backend", "GUI frontend")]
RAN = [(c, n) for _, c, n in GREEN]


@pytest.mark.parametrize(
    "rows, state",
    [
        (LABELLED, UNTESTED),
        ([("cancelled", "Changes"), *LABELLED], UNTESTED),
        ([("cancelled", "GUI backend"), *LABELLED, *RAN], "ok"),
        ([*RAN, *LABELLED], "ok"),
        ([("failure", "GUI frontend"), *LABELLED], "failed: GUI frontend"),
        ([("cancelled", "GUI backend")], "failed: GUI backend"),
    ],
    ids=["skipped", "cut", "label-off", "label-after", "failure-kept", "plain-cancel"],
)
def test_runs_the_label_skipped_are_not_ok(rows, state):
    assert ci_state(runs(*rows)) == state


RAW_BACKEND = (
    "needs.changes.outputs.gui_backend == 'true' && 'GUI backend' || "
    "'GUI backend (not run: changes unknown)'"
)
CUT = [("cancelled", "Changes"), ("cancelled", RAW_BACKEND)]
RAW_SKIPPED = [("skipped", "Changes"), ("skipped", RAW_BACKEND)]


@pytest.mark.parametrize(
    "rows, state",
    [
        (RAW_SKIPPED, UNTESTED),
        ([*CUT, *RAW_SKIPPED], UNTESTED),
        ([("failure", "Unit"), *RAW_SKIPPED], "failed: Unit"),
        ([("failure", "GUI backend"), *RAW_SKIPPED], "failed: GUI backend"),
        ([*CUT, *RAW_SKIPPED, *RAN], "ok"),
    ],
    ids=["label-only", "cut", "red-unit", "red-backend", "label-off"],
)
def test_raw_check_names_read_as_the_backend_check(rows, state):
    assert ci_state(runs(*rows)) == state


def test_untested_is_one_line_under_needs():
    assert needs(ENGINE, ALL_OK, UNTESTED) == [UNTESTED]


def test_a_wait_is_listed_under_needs():
    wait = "waits for batch claude/batch-a to land"
    assert needs(ENGINE, ALL_OK, "ok", [wait]) == [wait]


def test_an_ok_that_git_cannot_read_stays_old(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no repository here
    fetch_targets.cache_clear()
    markers = [("GK", "OK", OLD)]
    states = review_states(markers, HEAD)
    assert (
        carried(states, markers, ENGINE, 7, HEAD, "claude/x", "master")["GK"]
        == "old ok"
    )
    fetch_targets.cache_clear()
