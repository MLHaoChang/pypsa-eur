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
    ("completed", "success", "GUI backend (not run: no file in its filter changed)"),
    ("completed", "skipped", "GUI frontend"),
]
WORKFLOWS_DONE = [("Test", "completed", "success"), ("CodeQL", "completed", "success")]
# Required GK/UX reviews are tested on their own below; elsewhere they are waived.
WAIVE_REVIEWS = "GK: fixture; UX: fixture"


def run(
    clone,
    runs=GREEN,
    gh_exit=0,
    with_gh=True,
    comments=None,
    login="mlhaochang",
    branch="claude/feature",
    workflows=WORKFLOWS_DONE,
    script=SCRIPT,
    **env,
):
    """Run premerge.sh against a fake gh (check runs, workflow runs, comments)."""
    # The fake gh answers `workflows` for the actions/runs call, `comments`
    # (bodies) for the PR comments call and `runs` for everything else.
    env.setdefault("PREMERGE_WAIVE", WAIVE_REVIEWS)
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
            "comments = notes is not None and any('/comments?' in a for a in sys.argv)\n"
            "wf = any('/actions/runs' in a for a in sys.argv)\n"
            f"out = {wf_rows!r} if wf else notes if comments else {rows!r}\n"
            f"if '.head.ref' in sys.argv: sys.exit(print({branch!r}))\n"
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
    assert res.returncode == 0, res.stdout + res.stderr
    assert f"head:       {head}" in res.stdout
    assert "behind:     1 merge(s)" in res.stdout
    assert "RESULT: ok to merge" in res.stdout


def test_docs_only_overlap_passes(repos):
    remote, clone = repos
    commit(remote, {"docs/superpowers/OPEN-ITEMS.md": "x\ny\n"}, "master docs")
    publish_pr(remote, {"docs/superpowers/OPEN-ITEMS.md": "w\nx\n"})
    res = run(clone)
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == 0, res.stdout + res.stderr
    assert "vitest src/components/Card.test.tsx" in res.stdout
    assert "waived      code overlap" in res.stdout


def test_identical_overlap_passes(repos):
    """A cherry-pick of a change master already has leaves byte-identical files."""
    remote, clone = repos
    commit(remote, {"a.py": "a\nfix\n", "b.py": "b2\n"}, "master fix")
    publish_pr(remote, {"a.py": "a\nfix\n"}, "cherry-pick of the fix")
    res = run(clone)
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == code
    assert git(clone, "worktree", "list").count("\n") == 0


def test_unrelated_change_skips_semantic_tests(repos, tmp_path):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 1))
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == 0, res.stdout + res.stderr
    assert "test_assurance_contracts.py" in res.stdout


def test_assurance_neighbours_skip_the_semantic_tests(repos, tmp_path):
    remote, clone = repos
    publish_pr(remote, {"pypsa-gui/backend/harness/assurance_coverage.py": "x\n"})
    res = run(clone, PREMERGE_PYTHON=fake_python(tmp_path, 1))
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == 0, res.stdout + res.stderr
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
    assert res.returncode == verdict, out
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
    assert res.returncode == 0, res.stdout + res.stderr
    assert (
        "test_tool_error_kind_manifest.py" in res.stdout
        and "test_json_fragments.py" in res.stdout
    )
    assert "ChatPanel.manifest.test.tsx" in res.stdout


def test_green_checks_are_counted(repos):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone)
    assert res.returncode == 0, res.stdout + res.stderr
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


# What GitHub shows for a skipped or cut-off job: test.yaml's name expressions.
RAW_BACKEND = (
    "needs.changes.outputs.gui_backend == 'true' && 'GUI backend' || "
    "needs.changes.outputs.gui_backend == 'false' && "
    "'GUI backend (not run: no file in its filter changed)' || "
    "'GUI backend (not run: changes unknown)'"
)
RAW_SHARD = "GUI backend shard ${{ matrix.shard }}/8"
UNTESTED = "own tests skipped, needs the batch's full test"
# A run the label `lands-in-batch` skipped: the check API's rows have growing ids.
SKIPPED_RUN = [
    ("completed", "skipped", "Changes", "91"),
    ("completed", "skipped", RAW_BACKEND, "92"),
    ("completed", "skipped", "GUI frontend", "93"),
    ("completed", "skipped", RAW_SHARD, "94"),
]
# The label ends a push's run: during "Changes", or once the jobs have started.
CUT_EARLY = [
    ("completed", "cancelled", "Changes", "11"),
    ("completed", "cancelled", "Unit", "12"),
    ("completed", "cancelled", RAW_SHARD, "13"),
    ("completed", "cancelled", RAW_BACKEND, "14"),
]
CUT_LATE = [
    ("completed", "success", "Changes", "11"),
    ("completed", "cancelled", "GUI frontend", "12"),
    ("completed", "cancelled", "GUI backend shard 1/1", "13"),
    ("completed", "cancelled", "GUI backend pilot gate and QA drivers", "14"),
    ("completed", "cancelled", RAW_BACKEND, "15"),
]


def real_run(conclusion, first_id=11):
    shard, qa = "GUI backend shard 1/1", "GUI backend pilot gate and QA drivers"
    names = ("Changes", "Unit", "GUI backend", "GUI frontend", shard, qa)
    results = ("success", "success", conclusion, "success", "success", "success")
    return [
        ("completed", c, n, str(first_id + i))
        for i, (n, c) in enumerate(zip(names, results))
    ]


def judge(repos, rows):
    remote, clone = repos
    publish_pr(remote, {"a.py": "a2\n"})
    res = run(clone, runs=rows)
    return res.returncode, res.stdout.split("== checks")[1].split("== workflows")[0]


def test_only_skipped_is_not_a_pass(repos):
    code, out = judge(repos, [("completed", "success", "lint", "1"), *SKIPPED_RUN])
    assert code == 1 and UNTESTED in out and "all success" not in out


@pytest.mark.parametrize(
    "rows",
    [[], CUT_EARLY, CUT_LATE],
    ids=["label-only", "cut-during-changes", "cut-later"],
)
def test_a_labelled_head_is_untested_not_missing_checks(repos, rows):
    lint = ("completed", "success", "lint", "1")
    code, out = judge(repos, [lint, *rows, *SKIPPED_RUN])
    assert code == 1 and UNTESTED in out
    assert "not created yet" not in out and "cancelled" not in out, out


@pytest.mark.parametrize("cut", [CUT_EARLY, CUT_LATE], ids=["early", "late"])
def test_taking_the_label_off_clears_a_cut_run(repos, cut):
    code, out = judge(repos, [*cut, *SKIPPED_RUN, *real_run("success", 101)])
    assert code == 0 and UNTESTED not in out, out


def test_red_then_skipped_stays_red(repos):
    code, out = judge(repos, [*real_run("failure"), *SKIPPED_RUN])
    assert code == 1 and "failure" in out and UNTESTED not in out


def test_green_then_skipped_stays_green(repos):
    code, out = judge(repos, [*real_run("success"), *SKIPPED_RUN])
    assert code == 0 and UNTESTED not in out, out


def test_a_run_ended_by_the_label_reads_untested_not_failed(repos):
    code, out = judge(repos, [*real_run("cancelled"), *SKIPPED_RUN])
    assert code == 1 and UNTESTED in out and "cancelled" not in out, out


def test_a_failure_in_the_ended_run_stays(repos):
    rows = [*real_run("failure"), ("completed", "cancelled", "Integration", "20")]
    code, out = judge(repos, [*rows, *SKIPPED_RUN])
    assert code == 1 and "failure" in out and UNTESTED in out


def test_taking_the_label_off_can_go_green(repos):
    # First run ended by the label, then a full run after it came off.
    rows = [*real_run("cancelled"), *SKIPPED_RUN, *real_run("success", 101)]
    code, out = judge(repos, rows)
    assert code == 0 and UNTESTED not in out, out


def test_a_cancelled_run_without_a_label_skip_still_blocks(repos):
    code, out = judge(repos, real_run("cancelled"))
    assert code == 1 and "cancelled" in out and UNTESTED not in out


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
    assert f"GK OK @{old}: stale: review only:" in res.stdout, res.stdout + res.stderr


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
    assert res.returncode == 0, res.stdout + res.stderr
    assert "all completed" in res.stdout


@pytest.mark.parametrize(
    ("path", "who"),
    [
        ("pypsa-gui/backend/services/x.py", "GK"),
        ("gridspine/x.py", "GK"),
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
    res = run(clone, comments=[f"GK OK @{head}: checked"], PREMERGE_WAIVE="")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "GK required (e.g. gridspine/x.py): held" in res.stdout


@pytest.mark.parametrize("who", ["SECOND PASS", "SECURITY"])
def test_a_not_ok_from_the_other_two_reviewers_blocks(repos, who):
    remote, clone = repos
    head = publish_pr(remote, {"docs/x.md": "x\n"})
    no, ok = f"{who} NOT OK @{head}: fix it", f"{who} OK @{head}: fine"
    res = run(clone, comments=[ok, no])
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"{who} NOT OK" in res.stdout.split("RESULT: blocked")[1]
    res = run(clone, comments=[no, ok])
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
@pytest.mark.parametrize("who", ["SECOND PASS", "SECURITY"])
def test_an_ok_from_the_other_two_reviewers_must_be_on_the_head(
    repos, template_script, who, template
):
    remote, clone = repos
    old = publish_pr(remote, {"docs/x.md": "x\n"})
    head = publish_pr(remote, {"docs/x.md": "y\n"})
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    stale, no = f"{who} OK @{old}: fine", f"{who} NOT OK @{head}: fix it"
    # A later OK on an older commit does not clear a NOT OK on the head.
    for comments in ([stale], [no, stale]):
        res = run(clone, comments=comments, **kw)
        assert res.returncode == 1, res.stdout + res.stderr
        assert f"{who} OK" in res.stdout.split("RESULT: blocked")[1]
    res = run(clone, comments=[no, f"{who} OK @{head}: fine"], **kw)
    assert res.returncode == 0, res.stdout + res.stderr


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
    assert res.returncode == 0, res.stdout + res.stderr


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
    assert res.returncode == 0, res.stdout + res.stderr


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
    res = run(clone, comments=[], PREMERGE_WAIVE="GK: owner waived")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "WAIVED: owner waived" in res.stdout


@pytest.mark.parametrize(
    "path",
    [
        "scripts/coord/x.sh",
        "pypsa-gui/backend/tests/test_x.py",
        "pypsa-gui/frontend/src/X.test.tsx",
        "doc/x.md",
    ],
)
def test_coord_scripts_tests_and_docs_need_no_review(repos, path):
    remote, clone = repos
    publish_pr(remote, {path: "x\n"})
    res = run(clone, comments=[], PREMERGE_WAIVE="")
    assert "required (e.g." not in res.stdout, res.stdout


def test_an_ok_goes_stale_when_a_commit_changes_only_ungated_files(repos):
    """Owner decision OK-FRESH-1: a commit that changes docs needs a fresh OK."""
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


def batch_of(remote, name, files):
    """A batch branch off master, as the merge lead prepares one."""
    git(remote, "checkout", "-q", "-b", name, "master")
    commit(remote, files, name)
    git(remote, "checkout", "-q", "master")


NOTES = {".scratch/x/notes.md": "n\n", ".scratch/x/shot.small.png": "png\n"}


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_an_ok_carries_over_a_batch_merge_and_notes(repos, template_script, template):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
    merge_into_pr(remote, "claude/batch-a")
    publish_pr(remote, NOTES, "notes")
    git(remote, "checkout", "-q", "pr")
    git(remote, "mv", ".scratch/x/notes.md", ".scratch/x/more.md")
    git(remote, "rm", "-q", ".scratch/x/shot.small.png")
    publish_pr(remote, {}, "move and delete notes")
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    line = ok_line(clone, old, **(kw if template else {}))
    assert (
        "carries (clean merge of batch claude/batch-a, notes under .scratch/)" in line
    )


def refused(clone, old, **kw):
    """The lines premerge prints under a stale OK."""
    res = run(clone, comments=[f"GK OK @{old}: checked"], **kw)
    assert f"GK OK @{old}: stale: review only:" in res.stdout, res.stdout + res.stderr
    under = res.stdout.split(f"GK OK @{old}: stale: review only:\n")[1]
    return under.split("GK required")[0]


def test_hand_work_in_a_merge_names_the_files(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
    sha = merge_into_pr(remote, "claude/batch-a", {"other.py": "by hand\n"})
    assert f"{sha[:7]}" in refused(clone, old)
    assert "hand-merged: other.py" in refused(clone, old)


def test_a_merge_of_a_branch_that_is_no_batch_is_named(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/other", {"other.py": "o\n"})
    sha = merge_into_pr(remote, "claude/other")
    out = refused(clone, old)
    assert sha[:7] in out and "neither master nor a batch" in out


def test_the_pr_s_own_batch_branch_carries_no_side_merge(repos):
    """A PR opened from a claude/batch-* branch must not vouch for itself."""
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/side", {"other.py": "o\n"})
    head = merge_into_pr(remote, "claude/side")
    git(remote, "branch", "claude/batch-mine", head)
    assert "neither master nor a batch" in refused(clone, old)


@pytest.mark.parametrize(
    "files",
    [
        {".scratch/x/run.py": "print()\n"},
        {".scratch/x/notes.md": "n\n", "a.py": "a2\n"},
        {"docs/x.md": "d\n"},
        {"doc/release-notes.d/x.md": "d\n"},
    ],
    ids=["scratch-script", "code-among-notes", "docs", "release-note"],
)
def test_any_other_commit_is_named(repos, files):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    sha = publish_pr(remote, files, "the breaking one")
    assert f"{sha[:7]} the breaking one" in refused(clone, old)


@pytest.mark.parametrize(
    "source, target",
    [
        (".scratch/x/notes.md", "notes.md"),
        ("notes.md", ".scratch/x/notes.md"),
    ],
    ids=["out", "in"],
)
def test_a_rename_across_scratch_counts_both_sides(repos, source, target):
    remote, clone = repos
    old = publish_pr(remote, {source: "n\n", "gridspine/x.py": "x\n"})
    git(remote, "checkout", "-q", "pr")
    (remote / target).parent.mkdir(parents=True, exist_ok=True)
    git(remote, "mv", source, target)
    sha = publish_pr(remote, {}, "rename")
    assert sha[:7] in refused(clone, old)


@pytest.mark.parametrize("how", ["notes", "batch"])
def test_a_gate_file_pr_carries_no_more_than_master_merges(repos, how):
    remote, clone = repos
    old = publish_pr(remote, {"scripts/coord/x.sh": "x\n"})
    if how == "notes":
        publish_pr(remote, NOTES, "notes")
    else:
        batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
        merge_into_pr(remote, "claude/batch-a")
    assert "gate-file PR" in refused(clone, old)


WAIT = "waits for batch claude/batch-a to land"


def approved_pr_merging_a_batch(remote):
    """An OK on the PR, then a clean merge of a batch that nobody approved."""
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
    merge_into_pr(remote, "claude/batch-a")
    return old


def gate(clone, old, **kw):
    """(exit status, output) with the GK review required and not waived."""
    res = run(clone, comments=[f"GK OK @{old}: checked"], PREMERGE_WAIVE="", **kw)
    return res.returncode, res.stdout + res.stderr


def land(remote, ref):
    git(remote, "merge", "-q", "--no-ff", "-m", f"land {ref}", ref)


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_batch_merge_waits_until_the_batch_is_on_master(
    repos, template_script, template
):
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    status, out = gate(clone, old, **kw)
    assert status == 1, out
    assert f"GK OK @{old}: carries (clean merge of batch claude/batch-a)" in out
    assert f"{WAIT}: blocks" in out
    assert WAIT in out.split("RESULT: blocked")[1]
    land(remote, "claude/batch-a")
    status, out = gate(clone, old, **kw)
    assert status == 0, out
    assert f"GK OK @{old}: carries (clean master merge)" in out
    assert "waits for" not in out


def test_every_unlanded_batch_merge_is_waited_for(repos):
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    batch_of(remote, "claude/batch-b", {"b2.py": "o\n"})
    merge_into_pr(remote, "claude/batch-b")
    publish_pr(remote, NOTES, "notes")
    out = gate(clone, old)[1]
    assert f"{WAIT}: blocks" in out
    assert "waits for batch claude/batch-b to land: blocks" in out


@pytest.mark.parametrize("rebuilt_as", ["claude/batch-a2", "claude/batch-a"])
def test_a_batch_rebuilt_without_a_member_keeps_blocking(repos, rebuilt_as):
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    git(remote, "checkout", "-q", "-B", rebuilt_as, "master")
    commit(remote, {"kept.py": "k\n"}, "without the member")
    git(remote, "checkout", "-q", "master")
    land(remote, rebuilt_as)
    status, out = gate(clone, old)
    assert status == 1, out
    # A new name leaves the old branch waiting; a rewritten one loses the commit.
    want = WAIT if rebuilt_as == "claude/batch-a2" else f"GK OK @{old}: stale"
    assert want in out.split("== reviewer verdicts")[1]


def test_a_deleted_batch_branch_leaves_the_ok_stale(repos):
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    assert WAIT in gate(clone, old)[1]
    git(remote, "branch", "-D", "claude/batch-a")
    assert "neither master nor a batch" in refused(clone, old, PREMERGE_WAIVE="")


@pytest.mark.parametrize("batch", ["kept", "deleted"])
def test_equal_content_does_not_skip_the_wait(repos, batch):
    """The batch is reverted by hand: the tree is the approved one, the commits stay."""
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    git(remote, "checkout", "-q", "pr")
    git(remote, "rm", "-q", "other.py")
    publish_pr(remote, {}, "take the batch out again")
    if batch == "deleted":
        git(remote, "branch", "-D", "claude/batch-a")
        refused(clone, old)
        return
    status, out = gate(clone, old)
    assert status == 1, out
    assert "carries (same tree as the approved commit merged with master)" in out
    assert f"{WAIT}: blocks" in out


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_on_a_batch_pr_a_batch_merge_carries_no_ok(repos, template_script, template):
    """It waits for no batch, and any session can push a branch of that name."""
    remote, clone = repos
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = {"branch": "claude/batch-mine", **(kw if template else {})}
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    commit(remote, {"m.py": "m\n"}, "m")
    merge_into_pr(remote, "master")
    publish_pr(remote, NOTES, "notes")
    status, out = gate(clone, old, **kw)
    assert status == 0 and f"GK OK @{old}: carries" in out, out
    batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
    merge_into_pr(remote, "claude/batch-a")
    status, out = gate(clone, old, **kw)
    assert status == 1 and f"GK OK @{old}: stale" in out, out


def test_a_batch_list_that_cannot_be_read_blocks(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    fake = clone.parent / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text(
        '#!/bin/bash\n[[ "$1" == fetch && "$*" == *claude/batch-* ]] && exit 1\n'
        f'exec {shutil.which("git")} "$@"\n'
    )
    fake.chmod(0o755)
    status, out = gate(clone, old)
    assert status == 1 and "batch wait: not checked: blocks" in out, out


def test_a_batch_inside_a_merged_branch_is_waited_for(repos):
    remote, clone = repos
    publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
    git(remote, "checkout", "-q", "-b", "claude/other-pr", "master")
    git(remote, "merge", "-q", "--no-ff", "-m", "its batch", "claude/batch-a")
    git(remote, "checkout", "-q", "master")
    merge_into_pr(remote, "claude/other-pr")
    head = git(remote, "rev-parse", "refs/pull/7/head")
    status, out = gate(clone, head)
    assert status == 1 and f"{WAIT}: blocks" in out, out


def fixed_and_approved(remote):
    """A batch merged, a small fix on top, and the OK on that head."""
    approved_pr_merging_a_batch(remote)
    return publish_pr(remote, {"gridspine/x.py": "fixed\n"}, "small fix")


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_current_ok_does_not_remove_the_wait(repos, template_script, template):
    remote, clone = repos
    head = fixed_and_approved(remote)
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    status, out = gate(clone, head, **kw)
    assert status == 1, out
    assert f"GK OK @{head}: current" in out
    assert f"{WAIT}: blocks" in out
    assert WAIT in out.split("RESULT: blocked")[1]
    land(remote, "claude/batch-a")
    status, out = gate(clone, head, **kw)
    assert status == 0, out
    assert "waits for" not in out


def test_the_wait_is_printed_under_a_stale_ok_and_with_no_ok(repos):
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    publish_pr(remote, {"gridspine/x.py": "fixed\n"}, "small fix")
    out = gate(clone, old)[1]
    assert f"GK OK @{old}: stale" in out and f"{WAIT}: blocks" in out
    assert f"{WAIT}: blocks" in run(clone).stdout


def test_a_batch_pr_on_top_of_another_batch_does_not_wait(repos):
    remote, clone = repos
    head = fixed_and_approved(remote)
    git(remote, "branch", "claude/batch-top", head)
    status, out = gate(clone, head, branch="claude/batch-top")
    assert status == 0, out
    assert "waits for" not in out


@pytest.mark.parametrize("contains", ["at its tip", "below its tip"])
def test_a_batch_that_contains_the_pr_is_not_the_one_to_wait_for(repos, contains):
    remote, clone = repos
    old = approved_pr_merging_a_batch(remote)
    head = publish_pr(remote, {"gridspine/x.py": "fixed\n"}, "small fix")
    git(remote, "branch", "-D", "claude/batch-a")
    git(remote, "checkout", "-q", "-b", "claude/batch-7", head)
    if contains == "below its tip":
        commit(remote, {"member.py": "m\n"}, "another member")
    git(remote, "checkout", "-q", "master")
    assert "neither master nor a batch" in refused(clone, old, PREMERGE_WAIVE="")
    status, out = gate(clone, head)
    assert status == 1, out
    assert "waits for batch claude/batch-7" not in out
    assert "it names claude/batch-a" in out.split("RESULT: blocked")[1]


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_lost_batch_commit_is_named_under_a_current_ok(
    repos, template_script, template
):
    remote, clone = repos
    head = fixed_and_approved(remote)
    git(remote, "branch", "-D", "claude/batch-a")
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    status, out = gate(clone, head, **(kw if template else {}))
    assert status == 1, out
    assert "it names claude/batch-a" in out.split("RESULT: blocked")[1]


def test_stacked_work_under_a_current_ok_is_no_wait(repos):
    remote, clone = repos
    publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/other", {"other.py": "o\n"})
    head = merge_into_pr(remote, "claude/other")
    status, out = gate(clone, head)
    assert status == 0, out


@pytest.mark.parametrize("mode", ["symlink", "executable"])
def test_a_note_that_is_no_plain_file_is_named(repos, mode):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    git(remote, "checkout", "-q", "pr")
    note = remote / ".scratch" / "n.md"
    note.parent.mkdir()
    if mode == "symlink":
        note.symlink_to("../a.py")
    else:
        note.write_text("n\n")
        note.chmod(0o755)
    sha = publish_pr(remote, {}, "odd note")
    assert sha[:7] in refused(clone, old)


@pytest.mark.parametrize("moved_on", [True, False], ids=["merge", "equal-content"])
def test_a_directory_rename_split_is_no_clean_merge(repos, moved_on):
    """git exits 1 and lists no path for it."""
    remote, clone = repos
    commit(remote, {f"d/f{i}": f"{i}\n" * 9 for i in range(1, 5)}, "d")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    (remote / "a").mkdir()
    (remote / "b").mkdir()
    for name, to in (("f1", "a"), ("f2", "a"), ("f3", "b"), ("f4", "b")):
        git(remote, "mv", f"d/{name}", f"{to}/{name}")
    old = publish_pr(remote, {}, "split d")
    commit(remote, {"d/f5": "5\n"}, "f5")
    git(remote, "checkout", "-q", "pr")
    subprocess.run(
        ["git", "merge", "-q", "--no-ff", "--no-commit", "master"],
        cwd=remote,
        capture_output=True,
    )
    head = commit(remote, {}, "merge as it stands")  # a checkout would end the merge
    assert len(git(remote, "rev-list", "--parents", "-n1", head).split()) == 3
    git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "master")
    if moved_on:  # else the head is what git makes of the approved commit and master
        commit(remote, {"m.py": "m\n"}, "m")
    assert "hand-merged" in refused(clone, old)


def test_a_scratch_name_that_only_starts_like_a_note_is_named(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    sha = publish_pr(remote, {".scratch/x.md.py": "print()\n"}, "script")
    assert sha[:7] in refused(clone, old)


def test_a_gate_file_moved_away_still_makes_a_gate_file_pr(repos):
    remote, clone = repos
    commit(remote, {"scripts/coord/x.sh": "x\n"}, "gate file")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    git(remote, "mv", "scripts/coord/x.sh", "x.sh")
    old = publish_pr(remote, {}, "move it out")
    publish_pr(remote, NOTES, "notes")
    assert "gate-file PR" in refused(clone, old)


def test_a_merge_of_two_batches_at_once_is_named(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/batch-a", {"a2.py": "o\n"})
    batch_of(remote, "claude/batch-b", {"b2.py": "o\n"})
    git(remote, "checkout", "-q", "pr")
    git(remote, "merge", "-q", "--no-ff", "claude/batch-a", "claude/batch-b")
    git(remote, "update-ref", "refs/pull/7/head", "HEAD")
    git(remote, "checkout", "-q", "master")
    assert "merge of more than two parents" in refused(clone, old)


def test_a_merge_whose_first_parent_is_not_the_approved_line_is_named(repos):
    """master takes the approved commit and the PR is moved onto that merge."""
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    git(remote, "branch", "claude/batch-a", old)
    git(remote, "checkout", "-q", "-b", "side", "master")
    git(remote, "merge", "-q", "--no-ff", "-m", "other way round", "pr")
    git(remote, "update-ref", "refs/pull/7/head", "HEAD")
    git(remote, "checkout", "-q", "master")
    commit(remote, {"m.py": "m\n"}, "m")  # or the content alone would carry
    assert "first parent is not" in refused(clone, old)


def test_premerge_carries_nothing_when_git_cannot_answer(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    publish_pr(remote, NOTES, "notes")
    broken = clone.parent / "bin" / "git"  # only carries.py walks with --reverse
    broken.parent.mkdir()
    broken.write_text(
        f'#!/bin/sh\ncase "$*" in *--reverse*) exit 128;; esac\n'
        f'exec {shutil.which("git")} "$@"\n'
    )
    broken.chmod(0o755)
    out = refused(clone, old)
    assert "not decided: git rev-list" in out


def test_a_newer_not_ok_blocks_even_when_the_ok_carries(repos):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    head = publish_pr(remote, NOTES, "notes")
    res = run(
        clone,
        comments=[f"GK OK @{old}: checked", f"GK NOT OK @{head}: fix"],
        PREMERGE_WAIVE="",
    )
    assert res.returncode == 1
    assert "GK NOT OK" in res.stdout.split("RESULT: blocked")[1]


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
    assert (res.returncode == 0) is ok, res.stdout + res.stderr
    assert ("not created yet: GUI backend" in res.stdout) is not ok


def test_only_a_configured_reviewer_s_verdict_counts(repos):
    remote, clone = repos
    head = publish_pr(remote, {"gridspine/x.py": "x\n"})
    ok, no = f"GK OK @{head}: checked", f"GK NOT OK @{head}: fix it"

    def passes(comments, **kwargs):
        res = run(clone, comments=comments, PREMERGE_WAIVE="", **kwargs)
        return res.returncode == 0, res

    assert passes([ok])[0]  # the repository owner, by default
    approved, res = passes([ok], login="someone")
    assert not approved
    assert "skipped verdict by someone" in res.stderr
    logins = {"PREMERGE_REVIEWER_LOGINS": "gk-bot someone"}
    assert passes([ok], login="someone", **logins)[0]
    assert not passes([ok], **logins)[0]
    # A stranger's NOT OK does not block either.
    waived = run(clone, comments=[no], login="someone")
    assert waived.returncode == 0
    assert "skipped verdict by someone" in waived.stderr
    # A blank list is an error, not "any login".
    approved, res = passes([ok], PREMERGE_REVIEWER_LOGINS=" ")
    assert not approved
    assert "verdicts: not read" in res.stdout


def test_gk_gated_pr_without_survivors_section_reports_none_and_passes(repos):
    remote, clone = repos
    publish_pr(remote, {"gridspine/x.py": "x\n"})
    res = run(clone)  # the fake gh's PR body has no survivors section
    assert res.returncode == 0, res.stdout + res.stderr
    assert "mutants: none reported" in res.stdout


def test_ungated_pr_prints_no_mutants_line(repos):
    remote, clone = repos
    publish_pr(remote, {"scripts/coord/x.sh": "x\n"})
    res = run(clone)
    assert "mutants:" not in res.stdout
