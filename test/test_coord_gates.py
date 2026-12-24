# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""What a PR still needs: the cases the coordinator got wrong by hand on 2026-12-22."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts" / "coord"))

import pytest
from gates import (  # noqa: E402
    carried,
    ci_state,
    fetch_targets,
    names,
    needs,
    review_states,
)
from verdicts import verdicts  # noqa: E402

HEAD = "a" * 40
OLD = "b" * 40
ENGINE = ["gridspine/x.py"]
ALL_OK = {"GK": "ok", "SECOND PASS": "ok", "SECURITY": "ok", "UX": "ok"}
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
    assert left == ["SECURITY: settle whether it is needed"]


def test_screens_need_ux_and_tests_need_no_review():
    none = review_states([], HEAD)
    screen = needs(["pypsa-gui/frontend/src/App.tsx"], none, "ok")
    assert "UX: first review" in screen and "GK: first review" in screen
    assert needs(["pypsa-gui/frontend/src/App.test.tsx"], none, "ok") == []
    assert needs(["pypsa-gui/backend/tests/data/a.json"], none, "ok") == []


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
    states = dict.fromkeys(("GK", "SECOND PASS", "SECURITY", "UX"), "-")
    assert needs([path], states, "ok") == ["GK: first review", "SECURITY: first review"]


def test_a_skill_text_is_no_gate_file():
    states = dict.fromkeys(("GK", "SECOND PASS", "SECURITY", "UX"), "-")
    assert needs([".claude/skills/steward/SKILL.md"], states, "ok") == []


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
    ],
    ids=["notes", "code", "gate-file"],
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
    assert carried(states, markers, files, 7, head, "master")["GK"] == word


def test_an_ok_that_git_cannot_read_stays_old(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # no repository here
    fetch_targets.cache_clear()
    markers = [("GK", "OK", OLD)]
    states = review_states(markers, HEAD)
    assert carried(states, markers, ENGINE, 7, HEAD, "master")["GK"] == "old ok"
    fetch_targets.cache_clear()
