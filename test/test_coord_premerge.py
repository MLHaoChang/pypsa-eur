# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""Overlap, conflict, semantic-test and check-run gating of ``scripts/coord/premerge.sh``."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "coord" / "premerge.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None,
    reason="needs bash and git",
)


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo, files, msg):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """A remote with master and a PR branch forked from it, plus a clone."""
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "master")
    git(remote, "config", "user.email", "t@example.com")
    git(remote, "config", "user.name", "t")
    commit(
        remote,
        {"a.py": "a\n", "b.py": "b\n", "docs/superpowers/OPEN-ITEMS.md": "x\n"},
        "init",
    )
    git(remote, "branch", "pr")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(remote), str(clone))
    return remote, clone


def publish_pr(remote, files, msg="pr"):
    git(remote, "checkout", "-q", "pr")
    sha = commit(remote, files, msg)
    git(remote, "update-ref", "refs/pull/7/head", sha)
    git(remote, "checkout", "-q", "master")
    return sha


GREEN = [
    ("completed", "success", "Unit"),
    ("completed", "skipped", "Docs"),
    ("completed", "success", "Changes"),
    ("completed", "success", "GUI backend (affected tests only)"),
    ("completed", "skipped", "GUI frontend"),
]
WORKFLOWS_DONE = [("Test", "completed", "success"), ("CodeQL", "completed", "success")]
# Required GK/UX reviews are tested on their own below; elsewhere they are waived.
MEMBER = {"head": {"ref": "claude/x", "repo": {"full_name": "MLHaoChang/pypsa-eur"}}}
# Every check passed, but only a batch PR can be merged (batch_check.py).
READY = 3
WAIVE_REVIEWS = "GK: fixture; UX: fixture; SECOND PASS: fixture"


def run(
    clone,
    runs=GREEN,
    gh_exit=0,
    with_gh=True,
    comments=None,
    login="mlhaochang",
    workflows=WORKFLOWS_DONE,
    pr=MEMBER,
    script=SCRIPT,
    **env,
):
    """Run premerge.sh against a fake gh (check runs, workflow runs, comments)."""
    # The fake gh answers `workflows` for the actions/runs call, `comments`
    # (bodies) for the PR comments call and `runs` for everything else.
    env.setdefault("PREMERGE_WAIVE", WAIVE_REVIEWS)
    # Judge by these scripts, not by master's: the fixture's master has none.
    env.setdefault("PREMERGE_SCRIPTS", str(Path(script).parent))
    bin_dir = clone.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    if with_gh:
        gh = bin_dir / "gh"
        rows = "".join("\t".join(r) + "\n" for r in runs)
        wf_rows = "".join("\t".join(r) + "\n" for r in workflows)
        notes = (
            None
            if comments is None
            else "".join(
                json.dumps({"login": login, "body": body}) + "\n" for body in comments
            )
        )
        gh.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            f"notes = {notes!r}\n"
            "if sys.argv[2:] == ['repos/MLHaoChang/pypsa-eur/pulls/7']:\n"
            f"    sys.stdout.write({json.dumps(pr)!r})\n"
            f"    sys.exit({gh_exit})\n"
            "comments = notes is not None and any('/comments?' in a for a in sys.argv)\n"
            "wf = any('/actions/runs' in a for a in sys.argv)\n"
            f"out = {wf_rows!r} if wf else notes if comments else {rows!r}\n"
            "page = int(next((a.split('&page=')[1] for a in sys.argv if '&page=' in a), 1))\n"
            "sys.stdout.write(''.join(out.splitlines(True)[page * 100 - 100 : page * 100]))\n"
            f"sys.exit({gh_exit})\n"
        )
        gh.chmod(0o755)
        path = f"{bin_dir}:{os.environ['PATH']}"
    else:
        # Only the tools the script needs, so a real gh cannot leak in.
        for tool in (
            "git",
            "bash",
            "awk",
            "grep",
            "sed",
            "comm",
            "sort",
            "mktemp",
            "dirname",
            "python3",
        ):
            (bin_dir / tool).symlink_to(shutil.which(tool))
        path = str(bin_dir)
    return subprocess.run(
        ["bash", str(script), "7"],
        cwd=clone,
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": path, **env},
    )


def test_clean_no_overlap(repos):
    remote, clone = repos
    commit(remote, {"b.py": "b2\n"}, "master moves")
    head = publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone)
    assert res.returncode == READY, res.stdout + res.stderr
    assert f"head:       {head}" in res.stdout
    assert "behind:     1 merge(s)" in res.stdout
    assert "RESULT: ready for batch" in res.stdout


def test_docs_only_overlap_passes(repos):
    remote, clone = repos
    commit(remote, {"docs/superpowers/OPEN-ITEMS.md": "x\ny\n"}, "master docs")
    publish_pr(remote, {"docs/superpowers/OPEN-ITEMS.md": "w\nx\n"})
    res = run(clone)
    assert res.returncode == READY, res.stdout + res.stderr
    assert "docs-only  docs/superpowers/OPEN-ITEMS.md" in res.stdout


def test_code_overlap_blocks_even_when_clean(repos):
    remote, clone = repos
    commit(remote, {"a.py": "a\nmaster\n"}, "master code")
    publish_pr(remote, {"a.py": "pr\na\n"})
    res = run(clone)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "clean" in res.stdout
    assert "code       a.py" in res.stdout


BACKEND_TEST = "pypsa-gui/backend/tests/test_calc.py"


def overlapping_module(repos, tests=True):
    remote, clone = repos
    base = {"pypsa-gui/backend/services/calc.py": "x = 1\ny = 2\nz = 3\n"}
    if tests:
        base[BACKEND_TEST] = "def test_calc():\n    pass\n"
    git(remote, "checkout", "-q", "master")
    commit(remote, base, "add calc")
    git(remote, "branch", "-f", "pr", "master")
    git(clone, "pull", "-q")
    commit(
        remote,
        {"pypsa-gui/backend/services/calc.py": "x = 0\ny = 2\nz = 3\n"},
        "master edit",
    )
    publish_pr(remote, {"pypsa-gui/backend/services/calc.py": "x = 1\ny = 2\nz = 4\n"})
    return clone


def test_tested_code_overlap_is_waived(repos, tmp_path):
    clone = overlapping_module(repos)
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 0))
    assert res.returncode == READY, res.stdout + res.stderr
    assert "waived      code overlap (1 file(s))" in res.stdout
    assert "tests/test_calc.py" in res.stdout.split("waived      code overlap")[1]


def test_failing_overlap_test_blocks(repos, tmp_path):
    clone = overlapping_module(repos)
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 1))
    assert res.returncode == 1, res.stdout + res.stderr
    assert "waived" not in res.stdout
    assert "RESULT: blocked (semantic tests failed; overlap: 1 code file)" in res.stdout


def test_overlap_without_a_test_file_blocks_and_says_why(repos, tmp_path):
    clone = overlapping_module(repos, tests=False)
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 0))
    assert res.returncode == 1, res.stdout + res.stderr
    assert "no test     pypsa-gui/backend/services/calc.py" in res.stdout
    assert "overlap: 1 code file" in res.stdout


def test_frontend_overlap_runs_vitest(repos, tmp_path):
    remote, clone = repos
    src = "pypsa-gui/frontend/src/components/Card"
    commit(
        remote,
        {
            f"{src}.tsx": "a\nb\nc\n",
            f"{src}.test.tsx": "t\n",
            "pypsa-gui/backend/keep": "",
        },
        "add card",
    )
    git(remote, "branch", "-f", "pr", "master")
    git(clone, "pull", "-q")
    commit(remote, {f"{src}.tsx": "A\nb\nc\n"}, "master edit")
    publish_pr(remote, {f"{src}.tsx": "a\nb\nC\n"})
    vitest = tmp_path / "fakevitest"
    vitest.write_text('#!/bin/sh\necho vitest "$@"\nexit 0\n')
    vitest.chmod(0o755)
    res = run(
        clone, PREMERGE_PYTHON=fake_python(tmp_path, 0), PREMERGE_VITEST=str(vitest)
    )
    assert res.returncode == READY, res.stdout + res.stderr
    assert "vitest src/components/Card.test.tsx" in res.stdout
    assert "waived      code overlap" in res.stdout


def test_identical_overlap_passes(repos):
    """A cherry-pick of a change master already has leaves byte-identical files."""
    remote, clone = repos
    commit(remote, {"a.py": "a\nfix\n", "b.py": "b2\n"}, "master fix")
    publish_pr(remote, {"a.py": "a\nfix\n"}, "cherry-pick of the fix")
    res = run(clone)
    assert res.returncode == READY, res.stdout + res.stderr
    assert "identical  a.py" in res.stdout


def test_conflict_blocks(repos):
    remote, clone = repos
    commit(remote, {"b.py": "master\n"}, "master code")
    publish_pr(remote, {"b.py": "pr\n"})
    res = run(clone)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "CONFLICT:\n  b.py" in res.stdout
    assert "RESULT: blocked" in res.stdout


def fake_python(tmp_path, code):
    py = tmp_path / "fakepy"
    py.write_text(f'#!/bin/sh\necho ran "$@"\nexit {code}\n')
    py.chmod(0o755)
    return str(py)


@pytest.mark.parametrize(("code", "verdict"), [(0, "pass"), (1, "FAIL")])
def test_route_change_runs_semantic_tests(repos, tmp_path, code, verdict):
    remote, clone = repos
    publish_pr(remote, {"pypsa-gui/backend/routers/x.py": "route\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, code))
    assert f"semantic tests: {verdict}" in res.stdout, res.stdout + res.stderr
    assert "test_chat_tools_argshape.py" in res.stdout
    assert res.returncode == (READY if code == 0 else 1)
    assert git(clone, "worktree", "list").count("\n") == 0


def test_a_route_file_moved_away_still_runs_the_semantic_tests(repos, tmp_path):
    remote, clone = repos
    old = "pypsa-gui/backend/routers/x.py"
    commit(remote, {old: "line\n" * 20}, "before")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    (remote / "docs").mkdir(exist_ok=True)
    git(remote, "mv", old, "docs/x.py")
    git(remote, "update-ref", "refs/pull/7/head", commit(remote, {}, "move"))
    git(remote, "checkout", "-q", "master")
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 1))
    assert "semantic tests: FAIL" in res.stdout, res.stdout + res.stderr
    assert res.returncode == 1


def test_unrelated_change_skips_semantic_tests(repos, tmp_path):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 1))
    assert res.returncode == READY, res.stdout + res.stderr
    assert "not needed" in res.stdout


@pytest.mark.parametrize(
    "path",
    [
        "pypsa-gui/backend/services/project_acl.py",
        "pypsa-gui/backend/harness/mcp_server.py",
        "pypsa-gui/backend/routers/mcp.py",
    ],
)
def test_acl_and_mcp_changes_run_all_six_semantic_tests(repos, tmp_path, path):
    remote, clone = repos
    publish_pr(remote, {path: "x\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 0))
    assert res.returncode == READY, res.stdout + res.stderr
    for test in (
        "test_project_acl.py",
        "test_project_route_acl_policy.py",
        "test_harness_mcp_server.py",
    ):
        assert test in res.stdout
    assert "assistant inventory" not in res.stdout


@pytest.mark.parametrize(
    "path",
    [
        "pypsa-gui/backend/harness/calculations.py",
        "pypsa-gui/backend/harness/storage_calculations.py",
        "pypsa-gui/backend/harness/assurance_scope.py",
        "pypsa-gui/backend/harness/assurance.py",
        "pypsa-gui/backend/harness/effects.py",
        "pypsa-gui/backend/harness/assurance_contracts.py",
        "pypsa-gui/backend/harness/assurance_contracts.v1.json",
    ],
)
def test_assurance_contract_inputs_run_the_contract_snapshot_test(
    repos, tmp_path, path
):
    """A PR changing what the frozen assurance contracts are built from must
    run their snapshot test on the trial merge, or master's snapshot goes stale."""
    remote, clone = repos
    publish_pr(remote, {path: "x\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 0))
    assert res.returncode == READY, res.stdout + res.stderr
    assert "test_assurance_contracts.py" in res.stdout


def test_assurance_neighbours_skip_the_semantic_tests(repos, tmp_path):
    remote, clone = repos
    publish_pr(remote, {"pypsa-gui/backend/harness/assurance_coverage.py": "x\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 1))
    assert res.returncode == READY, res.stdout + res.stderr
    assert "test_assurance_contracts.py" not in res.stdout


def fake_vitest(tmp_path, code):
    vitest = tmp_path / "fakevitest"
    vitest.write_text(f'#!/bin/sh\necho vitest "$@"\nexit {code}\n')
    vitest.chmod(0o755)
    return str(vitest)


def test_catalogue_change_checks_the_inventory_and_the_tool_list_vitests(
    repos, tmp_path
):
    remote, clone = repos
    publish_pr(
        remote,
        {
            "pypsa-gui/backend/harness/catalogue.py": "x\n",
            "pypsa-gui/frontend/keep": "",
        },
    )
    res = run(
        clone,
        PREMERGE_PYTHON=fake_python(tmp_path, 0),
        PREMERGE_VITEST=fake_vitest(tmp_path, 0),
    )
    assert res.returncode == READY, res.stdout + res.stderr
    assert "smoke/assistant_inventory.py --check" in res.stdout
    assert "inventory: pass" in res.stdout
    assert (
        "vitest src/components/ChatPanel.test.tsx src/components/ChatPanel.sendRequest.test.tsx"
        in res.stdout
    )
    assert "frontend tool-list tests: pass" in res.stdout


REG = ".scratch/library-gap-implementation/register/source-consumer-register.json"


def overlapping_register(repos):
    remote, clone = repos
    git(remote, "checkout", "-q", "master")
    commit(
        remote,
        {
            REG: '{\n  "audited_master": "abc",\n  "a": 1,\n  "m": 2,\n  "z": 3\n}\n',
            "pypsa-gui/backend/keep": "",
        },
        "add register",
    )
    git(remote, "branch", "-f", "pr", "master")
    git(clone, "pull", "-q")
    commit(
        remote,
        {REG: '{\n  "audited_master": "abc",\n  "a": 0,\n  "m": 2,\n  "z": 3\n}\n'},
        "master register",
    )
    publish_pr(
        remote,
        {REG: '{\n  "audited_master": "abc",\n  "a": 1,\n  "m": 2,\n  "z": 4\n}\n'},
    )
    return clone


@pytest.mark.parametrize(("code", "verdict"), [(0, 0), (1, 1)])
def test_register_overlap_is_decided_by_the_register_check(
    repos, tmp_path, code, verdict
):
    """REGISTER-OVERLAP-1: a register-only overlap passes when, on the trial
    merge, build_register.py --check and the register tests pass."""
    clone = overlapping_register(repos)
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, code))
    out = res.stdout + res.stderr
    assert res.returncode == (READY if verdict == 0 else 1), out
    assert f"register   {REG}" in res.stdout
    assert "build_register.py --root . --master abc" in res.stdout
    if code == 0:
        assert "test_library_source_register.py" in res.stdout
        assert "waived      register overlap (1 file(s))" in res.stdout
    else:
        assert "register: FAIL" in res.stdout
        assert "overlap: 1 register file" in res.stdout
    assert git(clone, "worktree", "list").count("\n") == 0


def test_a_failing_tool_list_vitest_blocks(repos, tmp_path):
    remote, clone = repos
    publish_pr(
        remote,
        {
            "pypsa-gui/backend/services/chat_tools.py": "x\n",
            "pypsa-gui/frontend/keep": "",
        },
    )
    res = run(
        clone,
        PREMERGE_PYTHON=fake_python(tmp_path, 0),
        PREMERGE_VITEST=fake_vitest(tmp_path, 1),
    )
    assert res.returncode == 1
    assert "frontend tool-list tests failed" in res.stdout


def test_a_kind_fragment_runs_the_manifest_tests(repos, tmp_path):
    remote, clone = repos
    publish_pr(
        remote,
        {
            "pypsa-gui/tool-error-kinds.d/claude-x.json": "{}\n",
            "pypsa-gui/frontend/keep": "",
            "pypsa-gui/backend/keep": "",
        },
    )
    res = run(
        clone,
        PREMERGE_PYTHON=fake_python(tmp_path, 0),
        PREMERGE_VITEST=fake_vitest(tmp_path, 0),
    )
    assert res.returncode == READY, res.stdout + res.stderr
    assert (
        "test_tool_error_kind_manifest.py" in res.stdout
        and "test_json_fragments.py" in res.stdout
    )
    assert "ChatPanel.manifest.test.tsx" in res.stdout


def test_green_checks_are_counted(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone)
    assert res.returncode == READY, res.stdout + res.stderr
    assert "5 check run(s)" in res.stdout
    assert "all success or skipped" in res.stdout


@pytest.mark.parametrize(
    "row",
    [
        ("completed", "failure", "GUI backend"),
        ("in_progress", "-", "GUI backend shard 1/4"),
        ("completed", "cancelled", "Integration"),
    ],
)
def test_a_run_not_success_or_skipped_blocks_and_is_named(repos, row):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=[("completed", "success", "Unit"), row, *GREEN[2:]])
    assert res.returncode == 1
    checks = res.stdout.split("== checks")[1]
    assert "5 check run(s)" in checks
    assert row[2] in checks
    assert "Unit" not in checks
    assert "RESULT: blocked" in res.stdout


def test_no_runs_yet_blocks(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=[])
    assert res.returncode == 1
    assert "none yet" in res.stdout


@pytest.mark.parametrize("kw", [{"gh_exit": 1}, {"with_gh": False}])
def test_unreadable_checks_block(repos, kw):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, **kw)
    assert res.returncode == 1
    assert "checks: not read" in res.stdout


def test_no_runs_on_an_old_head_hints_at_a_master_merge(repos, monkeypatch):
    remote, clone = repos
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2020-01-01T00:00:00Z")
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=[])
    assert res.returncode == 1
    assert "no CI ran on this head" in res.stdout
    assert "merge master in, as a real merge commit" in res.stdout


def test_no_runs_on_a_fresh_head_has_no_hint(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=[])
    assert "none yet" in res.stdout
    assert "no CI ran" not in res.stdout


def test_a_stale_ok_with_many_changed_files_is_reported_not_a_crash(repos):
    # `head -15` closed the pipe on a long file list and premerge died with
    # SIGPIPE (exit 141) in the verdicts section (#790, 455 files).
    remote, clone = repos
    old = publish_pr(remote, {"a.py": "a2\n"})
    publish_pr(
        remote, {f"scripts/many/{'x' * 60}_{i:04}.py": "" for i in range(2000)}, "many"
    )
    res = run(clone, comments=[f"GK OK @{old}: checked"])
    assert res.returncode != 141, res.stdout + res.stderr
    assert f"GK OK @{old}: stale: changed since: " in res.stdout, (
        res.stdout + res.stderr
    )


def test_a_queued_main_workflow_blocks_even_with_green_checks(repos):
    # #1970: ciwait said READY on six green checks while Test was still queued.
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(
        clone, workflows=[("Test", "queued", "-"), ("CodeQL", "completed", "success")]
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert "Test (queued)" in res.stdout
    assert "workflows: 1 not completed" in res.stdout


def test_no_main_workflow_run_blocks(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, workflows=[("CodeQL", "completed", "success")])
    assert res.returncode == 1, res.stdout + res.stderr
    assert "Test workflow: not started on this head" in res.stdout
    assert "Test workflow not started" in res.stdout


def test_completed_workflows_pass(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone)
    assert res.returncode == READY, res.stdout + res.stderr
    assert "all completed" in res.stdout


@pytest.mark.parametrize(
    ("path", "who"),
    [
        ("pypsa-gui/backend/services/x.py", "GK"),
        ("gridspine/x.py", "GK"),
        ("pypsa-gui/frontend/scripts/smoke-x.mjs", "GK"),
        ("pypsa-gui/frontend/src/X.tsx", "UX"),
    ],
)
def test_a_required_review_without_an_ok_blocks(repos, path, who):
    remote, clone = repos
    publish_pr(remote, {path: "x\n"})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert res.returncode == 1, res.stdout + res.stderr
    assert (
        f"{who} required (e.g. {path}): no current or carried {who} OK: blocks"
        in res.stdout
    )
    assert f"{who} OK missing" in res.stdout


def test_a_current_ok_holds_the_required_review(repos):
    remote, clone = repos
    head = publish_pr(remote, {"gridspine/x.py": "x\n"})
    oks = [f"GK OK @{head}: checked", f"SECOND PASS OK @{head}: checked"]
    res = run(clone, comments=oks, PREMERGE_WAIVE="")
    assert res.returncode == READY, res.stdout + res.stderr
    assert "GK required (e.g. gridspine/x.py): held" in res.stdout
    assert "SECOND PASS required (e.g. gridspine/x.py): held" in res.stdout


@pytest.mark.parametrize("who", ["SECOND PASS", "SECURITY"])
def test_a_not_ok_from_the_other_two_reviewers_blocks(repos, who):
    remote, clone = repos
    head = publish_pr(remote, {"docs/x.md": "x\n"})
    no, ok = f"{who} NOT OK @{head}: fix it", f"{who} OK @{head}: fine"
    res = run(clone, comments=[ok, no])
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"{who} NOT OK" in res.stdout.split("RESULT: blocked")[1]
    res = run(clone, comments=[no, ok])
    assert res.returncode == READY, res.stdout + res.stderr


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
@pytest.mark.parametrize("who", ["SECOND PASS", "SECURITY"])
def test_an_ok_from_the_other_two_reviewers_must_be_on_the_head(
    repos, template_script, who, template
):
    remote, clone = repos
    old = publish_pr(remote, {"docs/x.md": "x\n"})
    head = publish_pr(remote, {"docs/x.md": "y\n"})
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {"PREMERGE_WAIVE": ""}
    stale, no = f"{who} OK @{old}: fine", f"{who} NOT OK @{head}: fix it"
    # A later OK on an older commit does not clear a NOT OK on the head.
    for comments in ([stale], [no, stale]):
        res = run(clone, comments=comments, **kw)
        assert res.returncode == 1, res.stdout + res.stderr
        assert f"{who} OK" in res.stdout.split("RESULT: blocked")[1]
    res = run(clone, comments=[no, f"{who} OK @{head}: fine"], **kw)
    assert res.returncode == (0 if template else READY), res.stdout + res.stderr


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
@pytest.mark.parametrize(
    "line",
    [
        "**SECURITY NOT OK @{sha}**: fix it",
        "## SECURITY NOT OK @{sha}: fix it",
        "Security NOT OK @{sha}: fix it",
        "SECURITY NOT OK {sha}: fix it",
        "SECURITY: NOT OK @{sha}: fix it",
        "SECURITY (9) **NOT-OK** @{sha}",
        "> - `SECURITY` review of {sha}: the verdict stays not ok",
    ],
)
def test_a_not_ok_that_does_not_parse_blocks_until_an_ok(
    repos, template_script, line, template
):
    remote, clone = repos
    head = publish_pr(remote, {"docs/x.md": "x\n"})
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    line = line.format(sha=head)
    res = run(clone, comments=[line], **kw)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "SECURITY NOT OK" in res.stdout.split("RESULT: blocked")[1]
    assert f"unreadable NOT OK by mlhaochang: {line[:80]}" in res.stderr
    res = run(clone, comments=[line, f"SECURITY OK @{head}: fine"], **kw)
    assert res.returncode == (0 if template else READY), res.stdout + res.stderr


@pytest.mark.parametrize(
    "body",
    [
        "Re GK NOT OK @{sha}: fixed",
        "Security OK {sha}: my NOT OK is met",
        "All asks are fixed\n\nSECURITY NOT OK was on the old head",
        "UX copy is not okay yet",
    ],
)
def test_a_comment_that_is_no_verdict_does_not_block(repos, body):
    remote, clone = repos
    head = publish_pr(remote, {"docs/x.md": "x\n"})
    res = run(clone, comments=[body.format(sha=head)])
    assert res.returncode == READY, res.stdout + res.stderr


def test_a_not_ok_on_the_second_page_of_comments_blocks(repos):
    remote, clone = repos
    head = publish_pr(remote, {"docs/x.md": "x\n"})
    notes = ["chat"] * 100 + [f"SECURITY NOT OK @{head}: fix it"]
    res = run(clone, comments=notes)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "SECURITY NOT OK" in res.stdout.split("RESULT: blocked")[1]


def test_a_waiver_is_printed_and_passes(repos):
    remote, clone = repos
    publish_pr(remote, {"pypsa-gui/backend/services/x.py": "x\n"})
    res = run(clone, comments=[], PREMERGE_WAIVE="GK: owner waived; SECOND PASS: too")
    assert res.returncode == READY, res.stdout + res.stderr
    assert "WAIVED: owner waived" in res.stdout


@pytest.mark.parametrize(
    "path",
    ["doc/x.md", ".scratch/x/test_x.md"],
)
def test_docs_need_no_review(repos, path):
    remote, clone = repos
    publish_pr(remote, {path: "x\n"})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert res.returncode == READY, res.stdout + res.stderr
    assert "required (e.g." not in res.stdout, res.stdout


@pytest.mark.parametrize("which", ["live", "template"])
@pytest.mark.parametrize(
    "path",
    [
        "pypsa-gui/backend/tests/test_x.py",
        "pypsa-gui/frontend/src/X.test.tsx",
        "pixi.lock",
    ],
)
def test_tests_alone_need_a_gk_ok(repos, request, path, which):
    """Owner decision TEST-REVIEW-1."""
    remote, clone = repos
    script, env = SCRIPT, {"PREMERGE_WAIVE": ""}
    if which == "template":
        script = request.getfixturevalue("template_script")
        env["PREMERGE_REVIEWER_LOGINS"] = "mlhaochang"
        text = script.read_text()
        assert text.count("\nbatches_only=0\n") == 1
        script.write_text(text.replace("\nbatches_only=0\n", "\nbatches_only=1\n"))
    head = publish_pr(remote, {path: "x\n"})
    res = run(clone, comments=[], script=script, **env)
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"GK required (e.g. {path}): no current" in res.stdout, res.stdout
    assert "SECOND PASS required" not in res.stdout
    ok = [f"GK OK @{head}: checked"]
    res = run(clone, comments=ok, script=script, **env)
    assert res.returncode == READY, res.stdout + res.stderr


def test_an_ok_goes_stale_when_a_commit_changes_only_ungated_files(repos):
    """Owner decision OK-FRESH-1: only a clean master merge carries an OK."""
    remote, clone = repos
    old = publish_pr(remote, {"pypsa-gui/frontend/src/A.tsx": "a\n"})
    publish_pr(remote, {"docs/x.md": "d\n"}, "docs")
    for who in ("GK", "UX"):
        res = run(clone, comments=[f"{who} OK @{old}: checked"])
        assert f"{who} OK @{old}: stale" in res.stdout, res.stdout


def merge_into_pr(remote, ref, resolve=None):
    """Merge ``ref`` into the PR; ``resolve`` (files) changes the merge's own tree."""
    git(remote, "checkout", "-q", "pr")
    git(remote, "merge", "-q", "--no-ff", "--no-commit", ref)
    for name, text in (resolve or {}).items():
        (remote / name).write_text(text)
    git(remote, "add", "-A")
    git(remote, "commit", "-q", "-m", f"merge {ref}")
    sha = git(remote, "rev-parse", "HEAD")
    git(remote, "update-ref", "refs/pull/7/head", sha)
    git(remote, "checkout", "-q", "master")
    return sha


@pytest.fixture
def template_script(tmp_path):
    """The template's premerge.sh with its placeholders filled in, as a new project has it."""
    source = SCRIPT.parents[2] / "templates/agent-coordination/files/scripts/coord"
    folder = tmp_path / "template"
    shutil.copytree(source, folder)
    path = folder / "premerge.sh"
    text = path.read_text().replace("{{BASE_BRANCH}}", "master")
    path.write_text(text.replace("{{REPO}}", "mlhaochang/x"))
    return path


def ok_line(clone, sha, **kw):
    res = run(clone, comments=[f"GK OK @{sha}: checked"], **kw)
    assert "RESULT:" in res.stdout, res.stdout + res.stderr
    return next(x for x in res.stdout.splitlines() if x.startswith(f"GK OK @{sha}"))


# Master moves on after each merge, so the head never equals the OK's tree merged with
# the current master: the walk over the commits decides, not the fallback.
@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_an_ok_carries_over_clean_master_merges(repos, template_script, template):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    for name in ("m1.py", "m2.py"):
        commit(remote, {name: "m\n"}, name)
        merge_into_pr(remote, "master")
    commit(remote, {"m3.py": "m\n"}, "m3")
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    line = ok_line(clone, old, **(kw if template else {}))
    assert "carries (clean master merge)" in line


def test_an_ok_is_stale_after_a_master_merge_changed_by_hand(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    commit(remote, {"m1.py": "m\n"}, "m1")
    merge_into_pr(remote, "master", {"gridspine/x.py": "slipped in\n"})
    commit(remote, {"m2.py": "m\n"}, "m2")
    assert "stale" in ok_line(clone, old)


def test_an_ok_is_stale_after_a_merge_of_another_branch(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    git(remote, "checkout", "-q", "-b", "other")
    commit(remote, {"other.py": "o\n"}, "other")
    merge_into_pr(remote, "other")
    assert "stale" in ok_line(clone, old)


def test_an_ok_on_a_commit_outside_the_head_s_history_is_stale(repos):
    """Rewritten history: only clean master merges follow, yet the OK's commit is gone."""
    remote, clone = repos
    base = publish_pr(remote, {"gridspine/x.py": "x\n"})
    gone = publish_pr(remote, {"gridspine/x.py": "reviewed\n"})
    git(clone, "fetch", "-q", "origin", "refs/pull/7/head")
    git(remote, "branch", "-f", "pr", base)
    commit(remote, {"m1.py": "m\n"}, "m1")
    merge_into_pr(remote, "master")
    commit(remote, {"m2.py": "m\n"}, "m2")
    assert "stale" in ok_line(clone, gone)


def test_quick_checks_green_without_the_test_workflow_checks_blocks(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=[("completed", "success", "Unit")])
    assert res.returncode == 1
    assert "not created yet: Changes" in res.stdout
    assert "RESULT: blocked" in res.stdout


SUITE = [
    ("completed", "success", name)
    for name in (
        "GUI backend",
        "GUI backend shard 1/2",
        "GUI backend shard 2/2",
        "GUI backend pilot gate and QA drivers",
    )
]


@pytest.mark.parametrize(
    "rows, ok",
    [
        (SUITE, True),
        (SUITE[:1], False),
        (SUITE[:2] + SUITE[3:], False),
        ([("completed", "skipped", SUITE[0][2]), *SUITE[1:]], False),
        ([("completed", "success", "GUI backend (not run: changes unknown)")], False),
        ([GREEN[3]], True),
    ],
    ids=["ran", "no-shards", "one-shard-missing", "skipped", "unknown", "not-needed"],
)
def test_a_backend_suite_that_did_not_run_is_no_pass(repos, rows, ok):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=GREEN[:3] + GREEN[4:] + rows)
    assert (res.returncode == READY) is ok, res.stdout + res.stderr
    assert ("not created yet: GUI backend" in res.stdout) is not ok


def test_a_kind_that_cannot_be_read_blocks(repos):
    remote, clone = repos
    publish_pr(remote, {"docs/x.md": "x\n"})
    res = run(clone, pr={"head": None})
    assert res.returncode == 1, res.stdout + res.stderr
    assert "batch or member: not read" in res.stdout.split("RESULT: blocked")[1]


def test_a_head_other_than_the_expected_one_blocks(repos):
    remote, clone = repos
    head = publish_pr(remote, {"a.py": "a2\n"})
    assert run(clone, PREMERGE_EXPECT_HEAD=head).returncode == READY
    res = run(clone, PREMERGE_EXPECT_HEAD="0" * 40)
    assert res.returncode == 1
    assert "the head is not the expected one" in res.stdout


GATE_FILES = [
    ".github/workflows/test_x.yaml",
    ".github/scripts/guard.py",
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".mcp.json",
    ".claude/hooks/guard.sh",
    ".claude/hooks/test-guard.sh",
    "templates/agent-coordination/files/dot-claude/settings.json",
    "templates/agent-coordination/files/dot-claude/hooks/guard.sh",
    "templates/agent-coordination/files/dot-github/workflows/x.yaml",
    "templates/agent-coordination/files/dot-github/scripts/guard.py",
    "templates/agent-coordination/files/scripts/coord/premerge.sh",
    "scripts/coord/premerge.sh",
    "scripts/coord/ci_required.py",
    "scripts/coord/verdicts.py",
    "scripts/coord/batch_check.py",
    "scripts/coord/gate_files.py",
    "scripts/coord/affected-tests.py",
    "scripts/coord/waivers.conf",
    "scripts/coord/test_helper.py",
    "scripts/coord/tests/conftest.py",
    ".gitattributes",
    "pypsa-gui/backend/pytest.ini",
    "pypsa-gui/backend/tests/conftest.py",
    "pypsa-gui/backend/tests/_shard.py",
    "pypsa-gui/backend/tests/run_qa_drivers.py",
    "pypsa-gui/backend/tools/check_shards.py",
    "pypsa-gui/frontend/scripts/template-journeys.mjs",
    "pypsa-gui/frontend/scripts/template-journeys-lib.mjs",
    "pypsa-gui/frontend/scripts/template-journeys-skips.mjs",
    "pypsa-gui/frontend/scripts/template-journeys-risk.mjs",
    "pytest.toml",
    "test/.pytest.toml",
    "test/.pytest.ini",
    "tox.ini",
    "tests/gridspine/setup.cfg",
    "pypsa-gui/frontend/vite.config.ts",
    "pypsa-gui/frontend/vitest.config.mts",
    "pypsa-gui/frontend/vitest.setup.ts",
    "pypsa-gui/frontend/vitest.workspace.ts",
    "scripts/coord/umlaut-\u00e4.py",
    "AGENTS.md",
    "pypsa-gui/AGENTS.md",
    ".claude/CLAUDE.md",
    "docs/CLAUDE.md",
    ".claude/agents/x.md",
    ".claude/skills/steward/SKILL.md",
    ".claude/skills/coordinator/SKILL.md",
    ".pixi/config.toml",
    "pypsa-gui/frontend/.npmrc",
    "pypsa-gui/frontend/tsconfig.json",
    "pypsa-gui/frontend/scripts/smoke-guided.mjs",
    "pypsa-gui/backend/tools/run_pilot_evaluation.py",
    "sitecustomize.py",
    "tests/usercustomize.py",
    "pypsa-gui/backend/x.pth",
    "templates/agent-coordination/files/dot-claude/skills/steward/SKILL.md",
]


@pytest.mark.parametrize("path", GATE_FILES)
def test_a_gate_file_needs_gk_and_security(repos, path):
    # GATE-FILES-1: named one by one, the files of the rule itself among them.
    remote, clone = repos
    head = publish_pr(remote, {path: "x\n"})
    gk, security = f"GK OK @{head}: checked", f"SECURITY OK @{head}: checked"
    second = f"SECOND PASS OK @{head}: checked"  # the scripts among them are code
    for comments, missing in [
        ([], ["GK", "SECURITY"]),
        ([gk], ["SECURITY"]),
        ([security], ["GK"]),
        ([gk, security], []),
    ]:
        # A waiver does not help.
        env = {
            "PREMERGE_WAIVE": "GK: no; SECURITY: no",
            "PREMERGE_TEMPLATE_SYNC": "skip",
        }
        res = run(clone, comments=[*comments, second], **env)
        assert (res.returncode == READY) is (not missing), res.stdout
        for who in ("GK", "SECURITY"):
            assert (f"{who} OK missing" in res.stdout) is (who in missing)


def test_a_second_pass_waiver_does_not_help_on_a_gate_file(repos):
    remote, clone = repos
    head = publish_pr(remote, {"scripts/coord/x.py": "x\n"})
    held = [f"GK OK @{head}: a", f"SECURITY OK @{head}: b"]
    env = {"PREMERGE_WAIVE": "SECOND PASS: no", "PREMERGE_TEMPLATE_SYNC": "skip"}
    res = run(clone, comments=held, **env)
    assert res.returncode == 1
    assert "SECOND PASS OK missing" in res.stdout
    res = run(clone, comments=[*held, f"SECOND PASS OK @{head}: c"], **env)
    assert res.returncode == READY, res.stdout


@pytest.mark.parametrize(
    "path",
    ["gridspine/x.py", "pypsa-gui/frontend/src/A.tsx", "pypsa-gui/backend/m.py"],
)
def test_code_needs_a_second_pass(repos, path):
    remote, clone = repos
    head = publish_pr(remote, {path: "x\n"})
    waive = "GK: fixture; UX: fixture"
    res = run(clone, comments=[], PREMERGE_WAIVE=waive)
    assert res.returncode == 1
    assert f"SECOND PASS required (e.g. {path}): no current" in res.stdout
    ok = [f"SECOND PASS OK @{head}: checked"]
    assert run(clone, comments=ok, PREMERGE_WAIVE=waive).returncode == READY


@pytest.mark.parametrize(
    "path",
    ["tests/gridspine/x.py", "pypsa-gui/frontend/src/A.test.tsx", "docs/x.md"],
)
def test_tests_and_docs_need_no_second_pass(repos, path):
    remote, clone = repos
    head = publish_pr(remote, {path: "x\n"})
    res = run(clone, comments=[f"GK OK @{head}: checked"], PREMERGE_WAIVE="")
    assert res.returncode == READY, res.stdout


@pytest.mark.parametrize("change", ["delete", "move"])
@pytest.mark.parametrize(
    "gate",
    [
        "scripts/coord/premerge.sh",
        ".github/workflows/x.yaml",
        ".claude/hooks/x.sh",
        "pixi.toml",
    ],
)
def test_a_gate_file_that_goes_away_needs_gk_and_security(repos, gate, change):
    remote, clone = repos
    text = "[tasks]\na = 'b'\n" if gate == "pixi.toml" else "line\n" * 20
    commit(remote, {gate: text}, "gate")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    if change == "delete":
        git(remote, "rm", "-q", gate)
    else:
        (remote / "docs").mkdir(exist_ok=True)
        git(remote, "mv", gate, "docs/old.sh")
    head = commit(remote, {}, change)
    git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "master")
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    reasons = res.stdout.split("RESULT: blocked")[1]
    assert "GK OK missing" in reasons and "SECURITY OK missing" in reasons, res.stdout


@pytest.mark.parametrize("later", ["gate", "docs", "master"])
def test_an_ok_for_a_gate_file_holds_only_on_the_exact_head(repos, later):
    remote, clone = repos
    old = publish_pr(remote, {"scripts/coord/x.sh": "x\n"})
    if later == "master":
        commit(remote, {"b.py": "b2\n"}, "master moves")
        git(remote, "checkout", "-q", "pr")
        git(remote, "merge", "-q", "--no-edit", "master")
        git(remote, "update-ref", "refs/pull/7/head", "HEAD")
        git(remote, "checkout", "-q", "master")
    else:
        path = "scripts/coord/x.sh" if later == "gate" else "docs/x.md"
        publish_pr(remote, {path: "y\n"}, "later")
    res = run(clone, comments=[f"GK OK @{old}: a", f"SECURITY OK @{old}: b"])
    assert res.returncode == 1
    assert f"GK OK @{old}: stale: scripts/coord/x.sh needs the OK" in res.stdout
    assert f"SECURITY OK @{old}: stale" in res.stdout


def test_an_ok_does_not_carry_over_a_commit_that_takes_a_gate_file_back(repos):
    remote, clone = repos
    publish_pr(remote, {"gridspine/a.py": "a\n", ".github/workflows/x.yaml": "x\n"})
    ok = git(remote, "rev-parse", "refs/pull/7/head")
    git(remote, "checkout", "-q", "pr")
    (remote / ".github/workflows/x.yaml").unlink()
    git(remote, "update-ref", "refs/pull/7/head", commit(remote, {}, "take it back"))
    git(remote, "checkout", "-q", "master")
    res = run(clone, comments=[f"GK OK @{ok}: checked"], PREMERGE_WAIVE="")
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"GK OK @{ok}: stale" in res.stdout


def test_a_security_not_ok_blocks_any_pr(repos):
    remote, clone = repos
    head = publish_pr(remote, {"a.py": "a2\n"})
    ok, no = f"SECURITY OK @{head}: a", f"SECURITY NOT OK @{head}: b"
    assert run(clone, comments=[no, ok]).returncode == READY
    res = run(clone, comments=[ok, no])
    assert res.returncode == 1
    assert "SECURITY NOT OK" in res.stdout


@pytest.mark.parametrize(
    "new, gated",
    [
        ('[feature.test.tasks]\ngui-tests = "true"\n[dependencies]\na = "1"\n', True),
        (
            '[feature.test.tasks]\ngui-tests = "pytest"\n[dependencies]\na = "2"\n',
            False,
        ),
    ],
)
def test_the_tasks_in_pixi_toml_are_gate_content(repos, new, gated):
    remote, clone = repos
    old = '[feature.test.tasks]\ngui-tests = "pytest"\n[dependencies]\na = "1"\n'
    commit(remote, {"pixi.toml": old}, "pixi")
    git(remote, "branch", "-f", "pr", "master")
    publish_pr(remote, {"pixi.toml": new})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert ("SECURITY OK missing" in res.stdout) is gated


def test_only_a_configured_reviewer_s_verdict_counts(repos):
    remote, clone = repos
    head = publish_pr(remote, {"gridspine/x.py": "x\n"})
    ok, no = f"GK OK @{head}: checked", f"GK NOT OK @{head}: fix it"

    def passes(comments, **kwargs):
        waive = "SECOND PASS: fixture"
        res = run(clone, comments=comments, PREMERGE_WAIVE=waive, **kwargs)
        return res.returncode == READY, res

    assert passes([ok])[0]  # the repository owner, by default
    approved, res = passes([ok], login="someone")
    assert not approved
    assert "skipped verdict by someone" in res.stderr
    logins = {"PREMERGE_REVIEWER_LOGINS": "gk-bot someone"}
    assert passes([ok], login="someone", **logins)[0]
    assert not passes([ok], **logins)[0]
    # A stranger's NOT OK does not block either.
    waived = run(clone, comments=[no], login="someone")
    assert waived.returncode == READY
    assert "skipped verdict by someone" in waived.stderr
    # A blank list is an error, not "any login".
    approved, res = passes([ok], PREMERGE_REVIEWER_LOGINS=" ")
    assert not approved
    assert "verdicts: not read" in res.stdout


def test_gk_gated_pr_without_survivors_section_reports_none_and_passes(repos):
    remote, clone = repos
    publish_pr(remote, {"gridspine/x.py": "x\n"})
    res = run(clone)  # the fake gh's PR body has no survivors section
    assert res.returncode == READY, res.stdout + res.stderr
    assert "mutants: none reported" in res.stdout


def test_ungated_pr_prints_no_mutants_line(repos):
    remote, clone = repos
    publish_pr(remote, {"docs/x.md": "x\n"})
    res = run(clone)
    assert "mutants:" not in res.stdout


@pytest.mark.parametrize(
    "path, old, new, gated",
    [
        ("pixi.toml", "", "[activation.env]\nPYTEST_ADDOPTS = '--co'\n", True),
        ("pixi.toml", "", "[feature.test.activation.env]\nA = '1'\n", True),
        ("pixi.toml", "", "[target.linux-64.activation.env]\nA = '1'\n", True),
        ("pixi.toml", "", "[feature.t.target.osx.activation.env]\nA = '1'\n", True),
        ("pixi.toml", "", "[dependencies]\na = '1'\n", False),
        ("pixi.toml", "", "[dependencies]\na = {version = '1'}\n", False),
        ("pixi.toml", "", "not toml", True),
        ("pixi.toml", "", "tasks = 1\nfeature = 2\n", True),
        ("pixi.toml", "", "[workspace]\nchannels = ['x']\n", True),
        ("pixi.toml", "", "[project]\nchannels = ['x']\n", True),
        ("pixi.toml", "", "[workspace]\nchannel-priority = 'disabled'\n", True),
        ("pixi.toml", "", "[workspace]\nname = 'x'\n", False),
        ("pixi.toml", "", "[feature.test]\nchannels = ['x']\n", True),
        ("pixi.toml", "", "[pypi-options]\nindex-url = 'https://x'\n", True),
        ("pixi.toml", "", "[feature.t.pypi-options]\nindex-url = 'https://x'\n", True),
        ("pixi.toml", "", "[pypi-dependencies]\na = {git = 'https://x'}\n", True),
        ("pixi.toml", "", "[feature.t.dependencies]\na = {url = 'https://x'}\n", True),
        ("pixi.toml", "", "[target.osx.pypi-dependencies]\na = {path = 'x'}\n", True),
        ("pixi.toml", "", "[pypi-dependencies]\na = {index = 'https://x'}\n", True),
        ("pixi.toml", "", "[dependencies]\na = {channel = 'x'}\n", True),
        (
            "pixi.toml",
            "[feature.test.tasks]\na = 'b'\n",
            "[feature.other.tasks]\na = 'b'\n",
            True,
        ),
        ("pypsa-gui/frontend/package.json", "{}", '{"scripts": {"test": "x"}}', True),
        (
            "pypsa-gui/frontend/package.json",
            "{}",
            '{"dependencies": {"a": "1"}}',
            False,
        ),
        ("pypsa-gui/frontend/package.json", "{}", "[]", True),
        ("pyproject.toml", "", "[tool.pytest.ini_options]\naddopts = '--co'\n", True),
        ("gridspine/pyproject.toml", "", "[tool.pytest]\naddopts = ['--co']\n", True),
        ("pyproject.toml", "", "[tool.ruff]\nline-length = 9\n", False),
    ],
)
def test_test_settings_in_a_toml_file_are_gate_content(repos, path, old, new, gated):
    remote, clone = repos
    before = old if path.endswith(".json") else "# a comment\n" + old
    commit(remote, {path: before}, "before")
    git(remote, "branch", "-f", "pr", "master")
    publish_pr(remote, {path: new})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert "RESULT:" in res.stdout, res.stderr
    assert ("SECURITY OK missing" in res.stdout) is gated


CONDA = "- conda: https://conda.anaconda.org/conda-forge/noarch/a-{}.conda\n"
PYPI = "- pypi: https://files.pythonhosted.org/packages/a-{}.whl\n"


@pytest.mark.parametrize(
    "new, gated",
    [
        (CONDA.format(2) + PYPI.format(3), False),
        (CONDA.format(1) + PYPI.format(1) + "- pypi: https://x.org/a/b.whl\n", True),
        (CONDA.format(1).replace("conda-forge", "other") + PYPI.format(1), True),
        (CONDA.format(1) + PYPI.format(1) + "- git+https://x.org/a\n", True),
        (CONDA.format(1) + PYPI.format(1) + '- pypi: "https:\\x2f/x.org/a"\n', True),
        (CONDA.format(1) + PYPI.format(1) + "- pypi: http://pypi.org/a/b\n", True),
    ],
)
def test_a_new_source_in_pixi_lock_is_gate_content(repos, new, gated):
    remote, clone = repos
    commit(remote, {"pixi.lock": CONDA.format(1) + PYPI.format(1)}, "before")
    git(remote, "branch", "-f", "pr", "master")
    publish_pr(remote, {"pixi.lock": new})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert "GK OK missing" in res.stdout, res.stdout + res.stderr
    assert "SECOND PASS OK missing" not in res.stdout
    assert ("SECURITY OK missing" in res.stdout) is gated


REGISTRY = "https://registry.npmjs.org"


@pytest.mark.parametrize(
    "name, old, new, gated",
    [
        ("package.json", {}, {"devDependencies": {"a": "^1.2 || ~3"}}, False),
        ("package.json", {}, {"dependencies": {"a": "npm:@b/c@1"}}, False),
        ("package.json", {}, {"bundleDependencies": ["a"]}, False),
        ("package.json", {}, {"dependencies": {"a": "git+https://x.org/a"}}, True),
        ("package.json", {}, {"devDependencies": {"a": "https://x.org/a.tgz"}}, True),
        ("package.json", {}, {"optionalDependencies": {"a": "file:a"}}, True),
        ("package.json", {}, {"dependencies": {"a": "owner/repo"}}, True),
        ("package.json", {}, {"overrides": {"a": "2"}}, True),
        ("package-lock.json", f"{REGISTRY}/a/1", f"{REGISTRY}/b/2", False),
        ("package-lock.json", f"{REGISTRY}/a/1", "https://x.org/a/1", True),
        ("package-lock.json", f"{REGISTRY}/a/1", "git+ssh://git@x.org/a", True),
        ("package-lock.json", f"{REGISTRY}/a/1", "file:a", True),
    ],
)
def test_a_new_source_of_npm_packages_is_gate_content(repos, name, old, new, gated):
    def text(value):
        if isinstance(value, str):
            value = {"packages": {"": {}, "node_modules/a": {"resolved": value}}}
        return json.dumps(value)

    remote, clone = repos
    path = f"pypsa-gui/frontend/{name}"
    commit(remote, {path: text(old)}, "before")
    git(remote, "branch", "-f", "pr", "master")
    publish_pr(remote, {path: text(new)})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert "GK OK missing" in res.stdout, res.stdout + res.stderr
    assert ("SECURITY OK missing" in res.stdout) is gated


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_gate_list_that_cannot_be_read_blocks(
    repos, tmp_path, template_script, template
):
    remote, clone = repos
    publish_pr(remote, {"docs/x.md": "x\n"})
    folder = template_script.parent
    if not template:
        folder = tmp_path / "live"
        shutil.copytree(SCRIPT.parent, folder)
    else:
        script = folder / SCRIPT.name
        text = script.read_text().replace("batches_only=0", "batches_only=1")
        script.write_text(text)
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": folder / SCRIPT.name}
    assert run(clone, comments=[], **kw).returncode == READY
    (folder / "gate_files.py").write_text("raise SystemExit(1)\n")
    res = run(clone, comments=[], **kw)
    assert res.returncode == 1
    assert "required reviews: not read" in res.stdout.split("RESULT: blocked")[1]


BOTH = ("GK", "SECOND PASS")
GATED = (*BOTH, "SECURITY")
REGISTER = ".scratch/library-gap-implementation/register/build_register.py"
# The changed files -> the reviews they need. One list for the merge check and gates.py.
REVIEWS = [
    (["gridspine/x.py"], BOTH),
    (["gridspine/handoff/test_battery.py"], BOTH),
    (["tests/gridspine/x.py"], ("GK",)),
    (["test/test_x.py"], ("GK",)),
    (["pypsa-gui/backend/tests/data/a.json"], ("GK",)),
    (["pypsa-gui/backend/tests/conftest.py"], ("GK", "SECURITY")),
    (["pypsa-gui/backend/m.py", "docs/a.md"], BOTH),
    (["pypsa-gui/backend/services/tests/x.py"], BOTH),
    (["pypsa-gui/backend/routers/test_x.py"], BOTH),
    (["pypsa-gui/frontend/src/A.tsx"], (*BOTH, "UX")),
    (["pypsa-gui/frontend/src/test/seedRows.ts"], BOTH),
    (["pypsa-gui/frontend/src/A.test.tsx"], ("GK",)),
    (["services/A.test.ts"], BOTH),
    (["pixi.lock", "docs/a.md"], ("GK",)),
    (["scripts/coord/x.py"], GATED),
    (["scripts/x.py"], BOTH),
    ([".github/workflows/x.yaml", "gridspine/x.py"], GATED),
    (["docs/a.md"], ()),
    (["doc/a.rst", "doc/release-notes.d/x.md", "doc/img/a.svg"], ()),
    ([".scratch/x/a.txt", ".scratch/x/shots/a.png", ".scratch/x/b.jpg"], ()),
    (["README.md"], ()),
    (["pypsa-gui/README.md"], BOTH),
    (["json.py"], BOTH),
    (["services/x.py"], BOTH),
    (["tools/x.py"], BOTH),
    (["rules/x.smk"], BOTH),
    (["Snakefile"], BOTH),
    (["docker/Dockerfile"], BOTH),
    (["config/test/x.yaml"], BOTH),
    ([".pre-commit-config.yaml"], BOTH),
    (["sitecustomize.py"], GATED),
    (["tests/sitecustomize.py"], ("GK", "SECURITY")),
    (["pypsa-gui/backend/usercustomize.py"], GATED),
    (["pypsa-gui/backend/x.pth"], GATED),
    ([REGISTER], BOTH),
    ([".scratch/x/run.sh"], BOTH),
    ([".scratch/x/data.json"], BOTH),
    (["docs/x.py"], BOTH),
    (["doc/conf.py"], BOTH),
    (["docs/agents/review-gk.md"], BOTH),
    ([".claude/skills/tdd/SKILL.md"], BOTH),
    ([".cursor/rules/x.mdc"], BOTH),
    ([".cursor/skills/x.md"], BOTH),
    (["AGENTS.md"], GATED),
    (["docs/CLAUDE.md"], GATED),
    ([".claude/skills/steward/SKILL.md"], GATED),
    ([".claude/skills/coordinator/SKILL.md"], GATED),
    ([".claude/commands/x.md"], GATED),
    ([".pixi/config.toml"], GATED),
    (["pypsa-gui/frontend/.npmrc"], GATED),
    (["pypsa-gui/frontend/tsconfig.node.json"], GATED),
    (["pypsa-gui/frontend/scripts/smoke-guided.mjs"], GATED),
    (["pypsa-gui/frontend/scripts/a-shots.mjs"], BOTH),
    (["pypsa-gui/backend/tools/run_pilot_evaluation.py"], GATED),
]


@pytest.mark.parametrize("files, want", REVIEWS, ids=lambda v: v[0] if v else "none")
def test_the_overview_asks_for_the_same_reviews(repos, monkeypatch, files, want):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from gates import needs, review_states

    remote, clone = repos
    publish_pr(remote, dict.fromkeys(files, "x\n"))
    env = {"PREMERGE_WAIVE": "", "PREMERGE_TEMPLATE_SYNC": "skip"}
    res = run(clone, comments=[], **env)
    left = needs(files, review_states([], "a" * 40), "ok")
    for who in ("GK", "SECOND PASS", "SECURITY", "UX"):
        assert (f"{who} OK missing" in res.stdout) is (who in want), res.stdout
        assert (f"{who}: first review" in left) is (who in want)


@pytest.mark.parametrize("kind", ["executable", "link", "no longer executable"])
def test_an_executable_or_a_link_is_no_note(repos, kind):
    remote, clone = repos
    note = remote / "docs/x.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("x\n")
    note.chmod(0o755 if kind == "no longer executable" else 0o644)
    commit(remote, {}, "before")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    if kind == "link":
        note.unlink()
        note.symlink_to("../a.py")
    else:
        note.chmod(0o755 if kind == "executable" else 0o644)
    git(remote, "update-ref", "refs/pull/7/head", commit(remote, {}, "mode"))
    git(remote, "checkout", "-q", "master")
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    for who in BOTH:
        assert f"{who} required (e.g. docs/x.md): no current" in res.stdout, res.stdout


def test_a_script_changed_on_both_sides_runs_only_once_reviewed(repos, tmp_path):
    """The register check of the trial merge runs build_register.py."""
    remote, clone = repos
    overlapping_register(repos)
    head = publish_pr(remote, {REGISTER: "x\n"})
    env = {"PREMERGE_PYTHON": fake_python(tmp_path, 0), "PREMERGE_WAIVE": ""}
    res = run(clone, comments=[], **env)
    assert res.returncode == 1
    assert "not run: the reviews are not complete" in res.stdout
    assert "build_register.py --root" not in res.stdout
    oks = [f"{who} OK @{head}: checked" for who in BOTH]
    res = run(clone, comments=oks, **env)
    assert res.returncode == READY, res.stdout + res.stderr
    assert "build_register.py --root" in res.stdout


@pytest.mark.parametrize("old", ["gridspine/a.py", "pypsa-gui/backend/a.py"])
def test_code_moved_out_of_a_reviewed_folder_needs_its_reviews(repos, old):
    remote, clone = repos
    commit(remote, {old: "line\n" * 20}, "before")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    (remote / "docs").mkdir(exist_ok=True)
    git(remote, "mv", old, "docs/a.md")
    git(remote, "update-ref", "refs/pull/7/head", commit(remote, {}, "move"))
    git(remote, "checkout", "-q", "master")
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert f"GK required (e.g. {old}): no current" in res.stdout, res.stdout


def test_a_file_master_edits_and_the_pr_moves_away_is_an_overlap(repos):
    remote, clone = repos
    text = "".join(f"line {i}\n" for i in range(20))
    commit(remote, {"gridspine/a.py": text}, "before")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    (remote / "docs").mkdir(exist_ok=True)
    git(remote, "mv", "gridspine/a.py", "docs/a.py")
    git(remote, "update-ref", "refs/pull/7/head", commit(remote, {}, "move"))
    git(remote, "checkout", "-q", "master")
    commit(remote, {"gridspine/a.py": text + "more\n"}, "master edits it")
    res = run(clone)
    section = res.stdout.split("== files changed on both sides")[1].split("\n== ")[0]
    assert "gridspine/a.py" in section, res.stdout


def test_a_file_with_a_non_ascii_name_changed_on_both_sides_is_an_overlap(repos):
    remote, clone = repos
    publish_pr(remote, {"gridspine/\u00e4.py": "one\n"})
    commit(remote, {"gridspine/\u00e4.py": "two\n"}, "master adds it too")
    res = run(clone)
    section = res.stdout.split("== files changed on both sides")[1].split("\n== ")[0]
    assert "code       gridspine/\u00e4.py" in section, res.stdout


def test_a_file_the_pr_edits_and_master_moves_away_is_an_overlap(repos):
    remote, clone = repos
    text = "".join(f"line {i}\n" for i in range(20))
    commit(remote, {"gridspine/a.py": text}, "before")
    git(remote, "branch", "-f", "pr", "master")
    publish_pr(remote, {"gridspine/a.py": text + "more\n"})
    (remote / "docs").mkdir(exist_ok=True)
    git(remote, "mv", "gridspine/a.py", "docs/a.py")
    commit(remote, {}, "master moves it")
    res = run(clone)
    section = res.stdout.split("== files changed on both sides")[1].split("\n== ")[0]
    assert "gridspine/a.py" in section, res.stdout
