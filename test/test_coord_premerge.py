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
    """
    A remote with master and a PR branch forked from it, plus a clone.

    Master loads every module of the app's folders, so a new file there counts as used
    (ONE-READER-1); ``bare_repos`` is the same without that.
    """
    return make_repos(tmp_path, LOADS_EVERYTHING)


@pytest.fixture
def bare_repos(tmp_path):
    return make_repos(tmp_path, {})


LOADS_EVERYTHING = {
    f"{folder}/loads_all.{ext}": text
    for folder, ext, text in [
        ("gridspine", "py", "pkgutil.walk_packages(path)\n"),
        ("pypsa-gui/backend/services", "py", "pkgutil.walk_packages(path)\n"),
        ("pypsa-gui/frontend/src", "ts", "import.meta.glob('./**/*.ts')\n"),
    ]
}


def make_repos(tmp_path, seed):
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "-q", "-b", "master")
    git(remote, "config", "user.email", "t@example.com")
    git(remote, "config", "user.name", "t")
    commit(
        remote,
        {"a.py": "a\n", "b.py": "b\n", "docs/superpowers/OPEN-ITEMS.md": "x\n", **seed},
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
WAIVE_REVIEWS = "GK: fixture; UX: fixture; SECOND PASS: fixture; SECURITY: fixture"


def run(
    clone,
    runs=GREEN,
    gh_exit=0,
    with_gh=True,
    comments=None,
    login="mlhaochang",
    branch="claude/feature",
    workflows=WORKFLOWS_DONE,
    pr=MEMBER,
    script=SCRIPT,
    args=("7",),
    batch_prs=(),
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
            "batch_repos = 'repos/MLHaoChang/pypsa-eur/pulls', 'repos/mlhaochang/x/pulls'\n"
            "if sys.argv[1:4] == ['api', '-X', 'GET'] and sys.argv[4] in batch_repos:\n"
            f"    sys.exit(print({json.dumps(json.dumps(list(batch_prs)))}))\n"
            "if sys.argv[2:] == ['repos/MLHaoChang/pypsa-eur/pulls/7']:\n"
            f"    sys.stdout.write({json.dumps(pr)!r})\n"
            f"    sys.exit({gh_exit})\n"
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
            "python3",
        ):
            (bin_dir / tool).symlink_to(shutil.which(tool))
        path = str(bin_dir)
    return subprocess.run(
        ["bash", str(script), *args],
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
    assert code == READY and UNTESTED not in out, out


def test_red_then_skipped_stays_red(repos):
    code, out = judge(repos, [*real_run("failure"), *SKIPPED_RUN])
    assert code == 1 and "failure" in out and UNTESTED not in out


def test_green_then_skipped_stays_green(repos):
    code, out = judge(repos, [*real_run("success"), *SKIPPED_RUN])
    assert code == READY and UNTESTED not in out, out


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
    assert code == READY and UNTESTED not in out, out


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


def asked_as_gate(res):
    """A gate file asks for SECURITY itself; a dependency list only as a boundary."""
    missing = "SECURITY OK missing" in res.stdout
    return missing and ", dependencies or install)" not in res.stdout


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


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_not_ok_of_no_single_reviewer_blocks(repos, template_script, template):
    remote, clone = repos
    head = publish_pr(remote, {"docs/x.md": "x\n"})
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    kinds = ("GK", "UX", "SECOND PASS", "SECURITY")
    oks = [f"{who} OK @{head}: fine" for who in kinds]
    waive = "; ".join(f"{who}: fixture" for who in kinds)
    line = "Review result: NOT OK"
    res = run(clone, comments=[line, *oks], PREMERGE_WAIVE=waive, **kw)
    assert res.returncode == 1, res.stdout + res.stderr
    assert "unreadable NOT OK" in res.stdout.split("RESULT: blocked")[1]
    res = run(clone, comments=[f"Re: {line}", *oks], PREMERGE_WAIVE=waive, **kw)
    assert res.returncode == (0 if template else READY), res.stdout + res.stderr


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
    lock = path == "pixi.lock"  # a dependency list: SECURITY too (SECURITY-ASK-1)
    assert ("SECURITY required" in res.stdout) is lock, res.stdout
    assert f"GK required (e.g. {path}): no current" in res.stdout, res.stdout
    assert "SECOND PASS required" not in res.stdout
    ok = [f"GK OK @{head}: checked"]
    if lock:
        ok.append(f"SECURITY OK @{head}: no review needed")
    res = run(clone, comments=ok, script=script, **env)
    assert res.returncode == READY, res.stdout + res.stderr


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


def stale_second_pass(clone, old):
    """What premerge prints for a SECOND PASS OK on ``old``, which must be stale."""
    res = run(clone, comments=[f"SECOND PASS OK @{old}: checked"])
    start = f"SECOND PASS OK @{old}: stale: review only:\n"
    assert start in res.stdout, res.stdout + res.stderr
    return res.stdout.split(start)[1].split("GK required")[0]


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
    assert "needs the OK on the exact head" in ok_line(clone, old)
    assert "gate-file PR" in stale_second_pass(clone, old)


def test_a_file_that_is_a_gate_file_by_its_contents_carries_no_notes(repos):
    remote, clone = repos
    old = publish_pr(remote, {"pixi.toml": '[tasks]\nt = "pytest"\n'})
    publish_pr(remote, NOTES, "notes")
    assert "gate-file PR" in stale_second_pass(clone, old)


def test_an_ordinary_change_of_a_partly_gated_file_carries_over_notes(repos):
    remote, clone = repos
    commit(remote, {"pixi.toml": "[dependencies]\n"}, "before")
    git(remote, "branch", "-f", "pr", "master")
    old = publish_pr(remote, {"pixi.toml": '[dependencies]\nnumpy = "*"\n'})
    publish_pr(remote, NOTES, "notes")
    assert "carries (notes under .scratch/)" in ok_line(clone, old)


def test_a_gate_list_that_cannot_be_read_is_no_carry(repos, tmp_path):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    head = publish_pr(remote, NOTES, "notes")
    git(clone, "fetch", "-q", "origin", "refs/pull/7/head")
    shutil.copy(SCRIPT.parent / "carries.py", tmp_path)  # without gate_files.py
    for folder, code in ((SCRIPT.parent, 0), (tmp_path, 2)):
        command = [sys.executable, "-I", str(folder / "carries.py")]
        res = subprocess.run(
            [*command, old, head, "origin/master"],
            cwd=clone,
            capture_output=True,
            text=True,
        )
        assert res.returncode == code, res.stdout + res.stderr
    assert "not decided: gate_files.py" in res.stdout


WAIT = "waits for batch claude/batch-a to land"


def approved_pr_merging_a_batch(remote):
    """An OK on the PR, then a clean merge of a batch that nobody approved."""
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "claude/batch-a", {"other.py": "o\n"})
    merge_into_pr(remote, "claude/batch-a")
    return old


def gate(clone, old, **kw):
    """(exit status, output) with the GK review required and not waived."""
    kw = {"PREMERGE_WAIVE": "SECOND PASS: fixture"} | kw
    res = run(clone, comments=[f"GK OK @{old}: checked"], **kw)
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
    assert status == (0 if template else READY), out
    assert f"GK OK @{old}: carries (clean master merge)" in out
    assert "waits for" not in out


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_closed_batch_is_not_waited_for_and_carries_no_ok(
    repos, template_script, template
):
    """The batch holds the member's old head, which the PR merged on its own."""
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    batch_of(remote, "member", {"other.py": "o\n"})
    batch_of(remote, "claude/batch-a", {"own.py": "o\n"})
    git(remote, "checkout", "-q", "claude/batch-a")
    git(remote, "merge", "-q", "--no-ff", "-m", "add member", "member")
    tip = git(remote, "rev-parse", "HEAD")
    git(remote, "checkout", "-q", "master")
    merge_into_pr(remote, "member")
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    status, out = gate(clone, old, **kw)
    assert f"{WAIT}: blocks" in out
    head = {"ref": "claude/batch-a", "sha": tip}
    head["repo"] = {"full_name": "mlhaochang/x" if template else "MLHaoChang/pypsa-eur"}
    closed = {"state": "closed", "merged_at": None, "head": head}
    status, out = gate(clone, old, batch_prs=[closed], **kw)
    assert "waits for batch" not in out and "batch wait" not in out, out
    assert f"GK OK @{old}: stale" in out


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
    assert status == (0 if template else READY), out
    assert f"GK OK @{old}: carries" in out, out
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
    assert status == (0 if template else READY), out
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
    assert status == READY, out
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
    assert status == READY, out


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


@pytest.mark.parametrize("args", [("7",), ("--verdicts", "7")], ids=["all", "member"])
@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_later_finance_ok_clears_a_finance_not_ok(
    repos, template_script, template, args
):
    remote, clone = repos
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    head = publish_pr(remote, {"gridspine/x.py": "y\n"})
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = {"args": args, "PREMERGE_WAIVE": ""} | (kw if template else {})
    held = [f"{who} OK @{head}: checked" for who in ("GK", "SECOND PASS")]
    no, stale, now = (
        f"FINANCE {v}" for v in (f"NOT OK @{head}", f"OK @{old}", f"OK @{head}")
    )
    ready = 0 if template or len(args) == 2 else READY

    def verdict(*notes):
        res = run(clone, comments=[*held, *notes], **kw)
        return res.returncode, res.stdout

    assert verdict()[0] == ready
    for notes in ([no], [now, no]):
        status, out = verdict(*notes)
        assert status == 1, out
        assert (
            f"FINANCE NOT OK @{head} is newer than the last FINANCE OK: blocks" in out
        )
    status, out = verdict(no, stale)
    assert status == ready, out
    assert f"FINANCE OK @{old}: not the current head (does not block)" in out
    status, out = verdict(no, now)
    assert status == ready, out
    assert f"FINANCE OK @{head}: current" in out and "not the current head" not in out


def test_a_gate_file_moved_away_still_makes_a_gate_file_pr(repos):
    remote, clone = repos
    commit(remote, {"scripts/coord/x.sh": "x\n"}, "gate file")
    git(remote, "branch", "-f", "pr", "master")
    git(remote, "checkout", "-q", "pr")
    git(remote, "mv", "scripts/coord/x.sh", "x.sh")
    old = publish_pr(remote, {}, "move it out")
    publish_pr(remote, NOTES, "notes")
    assert "needs the OK on the exact head" in ok_line(clone, old)
    assert "gate-file PR" in stale_second_pass(clone, old)


def with_two_merge_bases(remote):
    """Two branches the PR and master both merged, each with a gate file."""
    for name, code in (("a", "a.py"), ("b", "b.py")):
        files = {code: f"{name}1\n{name}2\n", f"scripts/coord/{name}.sh": "x\n"}
        batch_of(remote, f"claude/batch-{name}", files)
        merge_into_pr(remote, f"claude/batch-{name}")
    for name in "ab":
        land(remote, f"claude/batch-{name}")
    head = publish_pr(remote, {"a.py": "a1\npr\n", "b.py": "b1\npr\n"})
    bases = git(remote, "merge-base", "--all", "master", head).split()
    assert len(bases) == 2
    return head


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_a_head_that_holds_all_of_master_is_compared_with_master(
    repos, template_script, template
):
    remote, clone = repos
    head = with_two_merge_bases(remote)
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    status, out = gate(clone, head, **(kw if template else {}))
    assert status == (0 if template else READY), out
    assert "compared:   with master itself" in out
    assert "several merge bases" not in out
    overlap = out.split("since merge-base\n")[2].split("\n\n")[0]
    assert overlap == "none"
    assert "scripts/coord" not in out.split("== reviewer verdicts")[1]


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_several_merge_bases_are_compared_with_what_the_merge_changes(
    repos, template_script, template
):
    """Both sides of the diff count: the names are the same with either base."""
    remote, clone = repos
    text = "".join(f"{n}\n" for n in range(30))
    commit(remote, {"gridspine/f.py": text}, "f")
    git(remote, "branch", "-f", "pr", "master")
    for name in "ab":
        files = (
            {"gridspine/f.py": f"check\n{text}"} if name == "a" else {"b2.py": "b\n"}
        )
        batch_of(remote, f"claude/batch-{name}", files)
        merge_into_pr(remote, f"claude/batch-{name}")
    head = publish_pr(remote, {"gridspine/f.py": text.replace("25\n", "pr\n")})
    for name in "ab":
        land(remote, f"claude/batch-{name}")
    master = commit(remote, {"c.txt": "c\n"}, "master moves on")
    assert len(git(remote, "merge-base", "--all", "master", head).split()) == 2
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    out = run(clone, comments=[], PREMERGE_WAIVE="", **(kw if template else {})).stdout
    old, new = out.split("several merge bases: read git diff ")[1].split()[:2]
    assert old == master
    removed = git(clone, "diff", "-U0", old, new, "--", "gridspine/f.py").split("\n")
    assert [x for x in removed if x[0] == "-" and x[:3] != "---"] == ["-check", "-25"]
    assert git(clone, "diff", "--name-only", old, new) == "gridspine/f.py"


def overlap_of(out):
    return out.split("since merge-base\n")[2].split("\n\n")[0]


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_the_overlap_counts_from_all_merge_bases(repos, template_script, template):
    """What came in with one base is no overlap, unless both sides change it later."""
    remote, clone = repos
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    kw = kw if template else {}
    head = with_two_merge_bases(remote)
    commit(remote, {"c.txt": "c\n"}, "master moves on")
    _, out = gate(clone, head, **kw)
    assert "several merge bases" in out and overlap_of(out) == "none"
    # Master goes on with a file that the PR leaves alone.
    files = [f"scripts/coord/{name}.sh" for name in "ab"]
    commit(remote, dict.fromkeys(files, "master\n"), "master goes on")
    _, out = gate(clone, head, **kw)
    assert "several merge bases" in out and overlap_of(out) == "none"
    # Each came with one base only, and master takes it back: the other base is no proof.
    head = publish_pr(remote, dict.fromkeys(files, "x\npr\n"))
    git(remote, "rm", "-q", *files)
    git(remote, "commit", "-q", "-m", "master takes them back")
    _, out = gate(clone, head, **kw)
    assert overlap_of(out).splitlines() == [f"  code       {f}" for f in files]


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_merge_bases_that_conflict_with_each_other_still_count(
    repos, template_script, template
):
    remote, clone = repos
    for name in "ab":
        batch_of(remote, f"claude/batch-{name}", {"d.py": f"{name}\n"})
    for branch in ("pr", "master"):  # each merges both, and settles them the same way
        git(remote, "checkout", "-q", branch)
        git(remote, "merge", "-q", "--no-ff", "-m", branch, "claude/batch-a")
        ours = ("-s", "ours", "--no-ff", "-m", "b")
        git(remote, "merge", "-q", *ours, "claude/batch-b")
    commit(remote, {"c.txt": "c\n"}, "master moves on")
    head = publish_pr(remote, {"e.py": "e\n"})
    assert len(git(remote, "merge-base", "--all", "master", head).split()) == 2
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    status, out = gate(clone, head, **(kw if template else {}))
    assert status == (0 if template else READY), out
    assert overlap_of(out) == "  identical  d.py"


def test_with_several_merge_bases_what_master_has_is_not_the_pr_s_change(repos):
    remote, clone = repos
    head = with_two_merge_bases(remote)
    commit(remote, {"c.txt": "c\n"}, "master moves on")
    status, out = gate(clone, head)
    assert status == READY, out
    assert "several merge bases: read git diff" in out
    assert "SECURITY required" not in out
    assert "not needed (no live coordination file changed)" in out


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_several_merge_bases_and_a_conflict_block_a_member_too(
    repos, template_script, template
):
    remote, clone = repos
    head = with_two_merge_bases(remote)
    commit(remote, {"a.py": "new\na2\n"}, "master moves on")
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    status, out = gate(clone, head, **(kw if template else {}))
    assert status == 1 and "code       a.py" in out, out
    assert "several merge bases and no clean merge" in out.split("RESULT")[1]
    # A batch asks only for the member's reviews, and there no conflict is looked for.
    kw = {"PREMERGE_WAIVE": ""} | (kw if template else {})
    notes = [f"{who} OK @{head}: checked" for who in ("GK", "SECOND PASS", "SECURITY")]
    res = run(clone, comments=notes, args=("--verdicts", "7"), **kw)
    assert "== conflicts" not in res.stdout
    assert res.returncode == 1 and "several merge bases and no" in res.stdout, (
        res.stdout
    )


@pytest.mark.parametrize("template", [False, True], ids=["live", "template"])
def test_merge_rules_come_from_master_not_from_the_checkout(
    repos, template_script, template
):
    remote, clone = repos
    commit(remote, {"a.py": "master\n"}, "master moves on")
    publish_pr(remote, {"a.py": "pr\n"})
    (clone / ".gitattributes").write_text("*.py merge=union\n")
    kw = {"PREMERGE_REVIEWER_LOGINS": "mlhaochang", "script": template_script}
    res = run(clone, **(kw if template else {}))
    assert "CONFLICT:\n  a.py" in res.stdout, res.stdout + res.stderr
    assert res.returncode == 1


def with_a_submodule(remote, clone):
    """Master holds a submodule that .gitmodules asks git to leave out of a diff."""
    text = '[submodule "sub"]\n\tpath = sub\n\turl = ./x\n\tignore = all\n'
    (remote / ".gitmodules").write_text(text)
    move_the_submodule(remote, "1" * 40)
    git(remote, "branch", "-f", "pr", "master")
    git(clone, "pull", "-q")


def move_the_submodule(remote, sha):
    git(remote, "add", ".gitmodules")
    git(remote, "update-index", "--add", "--cacheinfo", f"160000,{sha},sub")
    git(remote, "commit", "-q", "-m", "submodule")
    return git(remote, "rev-parse", "HEAD")


def test_a_submodule_counts_whatever_gitmodules_says(repos):
    remote, clone = repos
    with_a_submodule(remote, clone)
    git(remote, "checkout", "-q", "pr")
    head = move_the_submodule(remote, "2" * 40)
    git(remote, "update-ref", "refs/pull/7/head", head)
    git(remote, "checkout", "-q", "master")
    move_the_submodule(remote, "3" * 40)
    out = run(clone, comments=[], PREMERGE_WAIVE="").stdout
    assert "code       sub" in out, out
    assert "SECOND PASS required (e.g. sub)" in out


def test_an_ok_does_not_carry_over_a_moved_submodule(repos):
    remote, clone = repos
    with_a_submodule(remote, clone)
    old = publish_pr(remote, {"gridspine/x.py": "x\n"})
    git(remote, "checkout", "-q", "pr")
    git(remote, "update-ref", "refs/pull/7/head", move_the_submodule(remote, "2" * 40))
    git(remote, "checkout", "-q", "master")
    assert "submodule" in refused(clone, old)


def test_what_the_head_itself_changes_still_asks_for_its_reviews(repos):
    remote, clone = repos
    with_two_merge_bases(remote)
    head = publish_pr(remote, {"scripts/coord/a.sh": "y\n"})
    status, out = gate(clone, head)
    assert "compared:   with master itself" in out
    assert "SECURITY required (e.g. scripts/coord/a.sh)" in out
    assert status == 1, out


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
    assert asked_as_gate(res) is gated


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
    assert asked_as_gate(res) is gated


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
        (CONDA.format("/../../../other/a") + PYPI.format(1), True),
        (CONDA.format("%2e") + PYPI.format(1), True),
        (CONDA.format(1) + "- pypi: https:/x.org/a\n", True),
        (CONDA.format(1) + "- pypi:\n    https:x.org/a\n", True),
        (CONDA.format(1) + PYPI.format(1) + "- pypi: ./a\n", True),
        (CONDA.format(1) + PYPI.format(1) + "  - b @ https:x.org/b\n", True),
        (CONDA.format(2) + PYPI.format(1) + "  purls:\n  - pkg:pypi/a\n", False),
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
    assert asked_as_gate(res) is gated


REGISTRY = "https://registry.npmjs.org"


def lock_v1(version):
    return {"lockfileVersion": 1, "dependencies": {"a": {"version": version}}}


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
        ("package-lock.json", lock_v1("1.0.0"), lock_v1("1.0.1"), False),
        ("package-lock.json", lock_v1("1.0.0"), lock_v1("http://x.org/a.tgz"), True),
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
    assert asked_as_gate(res) is gated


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
    (["gridspine/handoff/test_battery.py"], GATED),  # writes a file for others
    (["tests/gridspine/x.py"], ("GK",)),
    (["test/test_x.py"], ("GK",)),
    (["pypsa-gui/backend/tests/data/a.json"], ("GK",)),
    (["pypsa-gui/backend/tests/conftest.py"], ("GK", "SECURITY")),
    (["pypsa-gui/backend/m.py", "docs/a.md"], BOTH),
    (["pypsa-gui/backend/services/tests/x.py"], BOTH),
    (["pypsa-gui/backend/routers/test_x.py"], GATED),  # under a web route folder
    (["pypsa-gui/frontend/src/A.tsx"], (*BOTH, "UX")),
    (["pypsa-gui/frontend/src/test/seedRows.ts"], BOTH),
    (["pypsa-gui/frontend/src/A.test.tsx"], ("GK",)),
    (["services/A.test.ts"], BOTH),
    (["pixi.lock", "docs/a.md"], ("GK", "SECURITY")),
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
    (["docker/Dockerfile"], GATED),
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
    from boundary import asks
    from gate_files import asks_security

    monkeypatch.chdir(remote)
    asked = asks("master", "pr", asks_security)  # as gates.py reads it
    left = needs(files, review_states([], "a" * 40), "ok", asked=asked)
    for who in ("GK", "SECOND PASS", "SECURITY", "UX"):
        assert (f"{who} OK missing" in res.stdout) is (who in want), res.stdout
        first = any(line.startswith(f"{who}: first review") for line in left)
        assert first is (who in want)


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


SERVICES = "pypsa-gui/backend/services/adequacy"


@pytest.mark.parametrize(
    "files, on_master, unread",
    [
        ({f"{SERVICES}/fresh.py": "x = 1\n"}, {}, True),
        (
            {f"{SERVICES}/fresh.py": "x = 1\n", "test/test_fresh.py": "fresh\n"},
            {"docs/x.md": "fresh\n"},
            True,
        ),
        (
            {
                f"{SERVICES}/fresh.py": "x = 1\n",
                f"{SERVICES}/two.py": "from . import fresh\n",
            },
            {},
            True,  # named by a file of the same change
        ),
        # Each condition off.
        (
            {"pypsa-gui/frontend/src/components/Fresh.ts": "declare global {}\n"},
            {},
            False,
        ),
        ({f"{SERVICES}/fresh.py": "K = 'sk-abcdefgh1234'\n"}, {}, False),
        ({"pypsa-gui/backend/services/fresh.py": "x = 1\n"}, {}, False),
        ({f"{SERVICES}/zqpkg/__init__.py": "x = 1\n"}, {}, False),
        ({f"{SERVICES}/__init__.py": "x = 1\n"}, {}, False),
        (
            {"pypsa-gui/frontend/src/components/fresh.d.ts": "declare const x: 1\n"},
            {},
            False,
        ),
        ({f"{SERVICES}/fresh.py": "import os\nX = os.environ\n"}, {}, False),
        ({f"{SERVICES}/fresh.py": "@router.get('/x')\ndef x(): pass\n"}, {}, False),
        (
            {
                "pypsa-gui/frontend/src/components/Fresh.tsx": "export const x = () => fetch('/x')\n"
            },
            {},
            False,
        ),
        ({"pypsa-gui/frontend/src/pages/Fresh.tsx": "export const x = 1\n"}, {}, True),
        ({f"{SERVICES}/fresh.py": "x = 1\n", "a.py": "changed = 1\n"}, {}, False),
        ({"pypsa-gui/backend/routers/fresh.py": "x = 1\n"}, {}, False),
        ({f"{SERVICES}/fresh.json": "{}\n"}, {}, False),
        ({f"{SERVICES}/fresh.py": "import subprocess\n"}, {}, False),
        (
            {f"{SERVICES}/fresh.py": "x = 1\n", "scripts/coord/x.py": "x = 1\n"},
            {},
            False,
        ),
        (
            {f"{SERVICES}/fresh.py": "x = 1\n"},
            {"u.py": "from services import fresh\n"},
            False,
        ),
        (
            {f"{SERVICES}/fresh.py": "x = 1\n"},
            {"u.py": "from .fresh import x\n"},
            False,
        ),
        (
            {f"{SERVICES}/fresh.py": "x = 1\n"},
            {"u.py": 'importlib.import_module("services.fresh")\n'},
            False,
        ),
        ({f"{SERVICES}/fresh.py": "x = 1\n"}, {"u.py": 'PARTS = ["fresh"]\n'}, False),
        (
            {f"{SERVICES}/plug/fresh.py": "x = 1\n"},
            {"u.py": 'importlib.import_module(f"services.plug.{name}")\n'},
            False,
        ),
        (
            {"pypsa-gui/frontend/src/lib/Fresh.ts": "export const x = 1\n"},
            {"pypsa-gui/frontend/src/u.ts": "import { x } from './lib/Fresh'\n"},
            False,
        ),
    ],
)
def test_one_reader_for_a_new_part_that_nothing_uses(
    bare_repos, files, on_master, unread
):
    remote, clone = bare_repos
    if on_master:
        commit(remote, on_master, "there before")
    publish_pr(remote, files)
    res = run(clone, comments=[], PREMERGE_WAIVE="", PREMERGE_TEMPLATE_SYNC="skip")
    assert ("SECOND PASS OK missing" not in res.stdout) is unread, res.stdout
    assert ("new part that nothing uses (ONE-READER-1)" in res.stdout) is unread


def test_a_batch_that_uses_the_new_part_asks_the_second_reader(bare_repos):
    remote, clone = bare_repos
    publish_pr(remote, {f"{SERVICES}/fresh.py": "x = 1\n"})
    git(remote, "checkout", "-q", "-b", "claude/batch-x", "master")
    batch = commit(remote, {"u.py": "from services import fresh\n"}, "connects")
    git(remote, "checkout", "-q", "master")
    git(clone, "fetch", "-q", "origin", "claude/batch-x")
    res = run(clone, comments=[], PREMERGE_WAIVE="", PREMERGE_TREE=batch)
    assert "SECOND PASS OK missing" in res.stdout, res.stdout


def test_an_executable_part_keeps_the_second_reader(bare_repos):
    remote, clone = bare_repos
    git(remote, "checkout", "-q", "pr")
    part = remote / SERVICES / "fresh.py"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_text("x = 1\n")
    part.chmod(0o755)
    git(remote, "add", "-A")
    git(remote, "commit", "-q", "-m", "pr")
    git(remote, "update-ref", "refs/pull/7/head", git(remote, "rev-parse", "HEAD"))
    git(remote, "checkout", "-q", "master")
    res = run(clone, comments=[], PREMERGE_WAIVE="", PREMERGE_TEMPLATE_SYNC="skip")
    assert "SECOND PASS OK missing" in res.stdout, res.stdout


def test_a_changed_file_that_nothing_names_keeps_the_second_reader(bare_repos):
    remote, clone = bare_repos
    commit(remote, {f"{SERVICES}/old.py": "x = 1\n"}, "there before")
    git(remote, "branch", "-f", "pr", "master")
    publish_pr(remote, {f"{SERVICES}/old.py": "x = 2\n"})
    res = run(clone, comments=[], PREMERGE_WAIVE="", PREMERGE_TEMPLATE_SYNC="skip")
    assert "SECOND PASS OK missing" in res.stdout, res.stdout


def test_a_failed_search_is_not_read_as_nothing_found(monkeypatch):
    sys.path.insert(0, str(Path(__file__).parents[1] / "scripts/coord"))
    import gate_files

    monkeypatch.setattr(
        gate_files.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 128, "", "boom"),
    )
    with pytest.raises(RuntimeError):
        gate_files.naming("HEAD", ["fresh"])


def test_a_batch_is_the_tree_its_members_are_checked_for(monkeypatch):
    sys.path.insert(0, str(Path(__file__).parents[1] / "scripts/coord"))
    import batch_check

    envs = []
    monkeypatch.setattr(
        batch_check.subprocess,
        "run",
        lambda cmd, **kw: (
            envs.append(kw["env"]) or subprocess.CompletedProcess(cmd, 0, "")
        ),
    )
    assert batch_check.reviewed({"number": 1, "head": {"sha": "a"}}, "", "tree9")
    assert envs[0]["PREMERGE_TREE"] == "tree9"


def test_a_second_pass_not_ok_still_blocks_a_new_part(bare_repos):
    remote, clone = bare_repos
    head = publish_pr(remote, {f"{SERVICES}/fresh.py": "x = 1\n"})
    notes = [f"GK OK @{head}: checked", f"SECOND PASS NOT OK @{head}: no"]
    res = run(clone, comments=notes, PREMERGE_WAIVE="")
    assert "SECOND PASS NOT OK" in res.stdout and res.returncode == 1, res.stdout


def test_a_held_part_with_one_reader_needs_no_row_of_its_own(monkeypatch):
    """``UNREAD`` rows name files, not reviewers (HOLDS, ONE-READER-1)."""
    sys.path.insert(0, str(Path(__file__).parents[1] / "scripts/coord"))
    import batch_check

    rows = "GK\tf.py\nUNREAD\tf.py\n"
    note = [
        {
            "user": {"login": batch_check.REPO.split("/")[0]},
            "body": "GK OK @abc1234: ok",
        }
    ]
    seen = []
    monkeypatch.delenv("PREMERGE_REVIEWER_LOGINS", raising=False)
    monkeypatch.setattr(batch_check, "own_comparison", lambda *a: ["a", "b"])
    monkeypatch.setattr(batch_check, "gh_pages", lambda path: note)
    monkeypatch.setattr(batch_check, "verdicts", lambda *a: [("GK", "OK", "abc1234")])
    monkeypatch.setattr(
        batch_check.subprocess,
        "run",
        lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, rows),
    )
    assert batch_check.reviews_at(1, "abc1234", "m", "tree9") == ("GK", None)
    assert seen[0][-1] == "tree9"


@pytest.mark.parametrize("lists", [None, "skipped", "success"])
def test_premerge_requires_quick_checks_from_the_exact_head(repos, lists):
    remote, clone = repos
    head = publish_pr(
        remote, {".github/workflows/quick-checks.yaml": "name: Quick checks\n"}
    )
    runs = [*GREEN, ("completed", "success", "Quick checks: app build", "51")]
    if lists is not None:
        runs.append(("completed", lists, "Quick checks: lists", "52"))
    comments = [
        f"{who} OK @{head}: checked" for who in ("GK", "SECURITY", "SECOND PASS")
    ]
    result = run(clone, runs=runs, comments=comments)
    assert result.returncode == (READY if lists == "success" else 1), result.stdout
    if lists != "success":
        assert "Quick checks: lists" in result.stdout


def test_premerge_rejects_a_batch_tree_without_the_quick_workflow(repos):
    remote, clone = repos
    head = publish_pr(remote, {"docs/page.md": "content\n"})
    batch = {
        "state": "open",
        "base": {"ref": "master"},
        "head": {
            "ref": "claude/batch-987",
            "sha": head,
            "repo": {"full_name": "MLHaoChang/pypsa-eur"},
        },
    }
    result = run(clone, pr=batch, comments=[])
    assert result.returncode == 1, result.stdout
    assert ".github/workflows/quick-checks.yaml" in result.stdout
