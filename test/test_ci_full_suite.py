# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Which runs of ``test.yaml`` are full runs, and what their checks are called (CI-FULL-1).

The backend suite and the browser journeys run in full on a batch PR, on master, on the
schedule and on a manual run. Every other pull request runs the tests its files affect,
and its check must not look like the full suite's. The workflow's own expressions are
evaluated here, and its own scripts are run, so a change to either is noticed.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
REPO = "MLHaoChang/pypsa-eur"
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/test.yaml").read_text())
TRIGGERS = WORKFLOW[True]  # YAML 1.1 reads the key `on` as true
JOBS = WORKFLOW["jobs"]
FULL_JOBS = [
    "gui-backend-tests",
    "gui-backend-qa",
    "gui-owner-journeys",
    "gui-template-journeys",
]

sys.path.insert(0, str(ROOT / "scripts/coord"))
import batch_check  # noqa: E402
import ci_required  # noqa: E402

TOKEN = re.compile(r"\s*('[^']*'|&&|\|\||==|!=|!|[(),]|[A-Za-z_][\w.*-]*)")


def evaluate(expression, context):
    """The value of a GitHub Actions expression; an unknown name is an error."""

    def same(a, b):  # GitHub ignores case when it compares text
        a, b = (x.casefold() if isinstance(x, str) else x for x in (a, b))
        return a == b

    known = {
        "startsWith": lambda a, b: (a or "").casefold().startswith(b.casefold()),
        "cancelled": lambda: False,
        "contains": lambda a, b: b in a,
        "format": lambda text, *values: text.format(*values),
        "same": same,
    }
    text = expression.strip().removeprefix("${{").removesuffix("}}").strip()
    out, end = [], 0
    while end < len(text):
        found = TOKEN.match(text, end)
        assert found, f"cannot read {text[end:]!r}"
        token, end = found[1], found.end()
        if token in ("&&", "||", "!"):
            token = {"&&": " and ", "||": " or ", "!": " not "}[token]
        elif token[0].isalpha() and token not in known:
            token = f"context[{token!r}]"
        out.append(token)
    # Every comparison here is between two single values: a == b -> same(a, b)
    for i in reversed([i for i, t in enumerate(out) if t in ("==", "!=")]):
        call = f"same({out[i - 1]}, {out[i + 1]})"
        out[i - 1 : i + 2] = [f"(not {call})" if out[i] == "!=" else call]
    return eval("".join(out), {"__builtins__": {}, "context": context, **known})


def fill(text, context):
    """``text`` with each ``${{ }}`` in it replaced by its value, as GitHub does."""
    return re.sub(
        r"\$\{\{.*?\}\}", lambda m: str(evaluate(m[0], context)), text, flags=re.S
    )


def event(
    name="pull_request",
    branch="",
    repo=REPO,
    ref="refs/pull/7/merge",
    run="1",
    action="synchronize",
    label=None,
    state="open",
    labels=(),
):
    return {
        "github.event_name": name,
        "github.head_ref": branch,
        "github.event.pull_request.head.repo.full_name": repo,
        "github.repository": REPO,
        "github.workflow": "Test",
        "github.ref": ref,
        "github.run_id": run,
        "github.event.action": action,
        "github.event.label.name": label,
        "github.event.pull_request.state": state,
        "github.event.pull_request.labels.*.name": labels,
    }


def is_full(context):
    return evaluate(JOBS["changes"]["outputs"]["full"], context)


def check_name(context, full):
    return evaluate(
        JOBS["gui-backend"]["name"], {**context, "needs.changes.outputs.full": full}
    )


def test_a_batch_branch_of_this_repository_is_a_full_run():
    context = event(branch=f"{batch_check.BATCH_PREFIX}2026-12-22")
    assert is_full(context) is True
    assert check_name(context, "true") == "GUI backend"


@pytest.mark.parametrize("name", ["push", "schedule", "workflow_dispatch"])
def test_every_run_that_is_not_for_a_pull_request_is_full(name):
    assert is_full(event(name, repo=None, ref="refs/heads/master")) is True


@pytest.mark.parametrize(
    "branch, repo",
    [
        ("claude/batch-1", "someone/pypsa-eur"),
        ("claude/batch-1", "MLHaoChang/pypsa-eur-2"),
        ("claude/batch-1", None),  # the fork was deleted
        ("claude/batch", REPO),
        ("claude/batches-1", REPO),
        ("claude/x-batch-1", REPO),
        ("x/claude/batch-1", REPO),
        ("claude/ci-x", REPO),
    ],
)
def test_a_fork_or_a_similar_branch_name_is_no_full_run(branch, repo):
    context = event(branch=branch, repo=repo)
    assert is_full(context) is False
    assert check_name(context, "false") == ci_required.AFFECTED_ONLY


def test_the_branch_name_is_only_compared_with_a_batch_name():
    # Anyone can name a branch, so its name must never reach a shell.
    text = (ROOT / ".github/workflows/test.yaml").read_text()
    named = r"head_ref|head\.ref|head\.label"
    compared = "startsWith(github.head_ref, 'claude/batch-')"
    assert re.search(named, text.replace(compared, "")) is None
    places = (JOBS["changes"]["outputs"]["full"], JOBS["changes"]["if"])
    places += (WORKFLOW["concurrency"]["group"],)
    assert sum(p.count(compared) for p in places) == text.count(compared)


def test_the_check_has_the_full_suite_s_name_only_on_a_full_run():
    pr = event(branch="claude/batch-1")
    manual = event("workflow_dispatch", repo=None, ref="refs/heads/master")
    assert check_name(manual, "true") == "GUI backend (manual run)"
    assert check_name(pr, "") == "GUI backend (not run: changes unknown)"
    for name in ("push", "schedule"):
        assert check_name(event(name), "true") == "GUI backend"


@pytest.mark.parametrize("job", FULL_JOBS)
@pytest.mark.parametrize("full", ["true", "false", ""])
def test_the_full_jobs_depend_on_nothing_but_a_full_run(job, full):
    # No paths filter may switch one off: a batch that lost a journey would merge.
    assert JOBS[job]["needs"] == "changes"
    context = {"needs.changes.outputs.full": full}
    assert evaluate(JOBS[job]["if"], context) is (full == "true")
    assert "steps." not in JOBS["changes"]["outputs"]["full"]


def test_the_selection_runs_exactly_when_the_run_is_not_full():
    for full in ("true", "false", ""):
        context = {"needs.changes.outputs.full": full}
        want = full == "false"
        assert evaluate(JOBS["gui-backend-select"]["if"], context) is want
    # No `if:`: it is skipped with the selection, and does not start when that fails.
    assert "if" not in JOBS["gui-backend-affected"]
    assert JOBS["gui-backend-affected"]["needs"] == "gui-backend-select"


def test_the_merge_check_asks_for_the_jobs_of_a_full_run():
    shards = JOBS["gui-backend-tests"]
    names = {
        shards["name"].replace("${{ matrix.shard }}", str(i))
        for i in shards["strategy"]["matrix"]["shard"]
    }
    names |= {JOBS["gui-backend-qa"]["name"], "GUI backend"}
    assert ci_required.backend_missing(names) == []
    for name in names:
        assert ci_required.backend_missing(names - {name})
    journeys = {JOBS[j]["name"] for j in FULL_JOBS if j.endswith("journeys")}
    assert journeys == set(batch_check.JOURNEYS)


GREEN_FULL = {
    "FULL": "true",
    "CHANGES": "success",
    "TESTS": "success",
    "QA": "success",
    "SELECT": "skipped",
    "AFFECTED": "skipped",
}
GREEN_AFFECTED = {
    "FULL": "false",
    "CHANGES": "success",
    "TESTS": "skipped",
    "QA": "skipped",
    "SELECT": "success",
    "AFFECTED": "success",
}


def require_every_job(results):
    step = JOBS["gui-backend"]["steps"][0]
    assert set(step["env"]) == set(results)
    return subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], **results},
        capture_output=True,
    ).returncode


@pytest.mark.parametrize("green", [GREEN_FULL, GREEN_AFFECTED])
def test_the_backend_check_is_green_only_if_every_job_of_its_kind_is(green):
    assert require_every_job(green) == 0
    for name, result in green.items():
        if result == "success":
            for other in ("failure", "skipped", "cancelled", ""):
                assert require_every_job({**green, name: other}) != 0
    assert require_every_job({**green, "FULL": ""}) != 0


def test_the_workflow_token_only_reads():
    assert WORKFLOW["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert not [name for name, job in JOBS.items() if "permissions" in job]
    assert set(TRIGGERS) == {"push", "pull_request", "schedule", "workflow_dispatch"}


def test_a_master_run_is_never_cancelled_and_a_pull_request_keeps_one():
    concurrency = WORKFLOW["concurrency"]
    assert concurrency["cancel-in-progress"] is True

    def group(**kw):
        return fill(concurrency["group"], event(**kw))

    # Two merges, a schedule and a manual run on master: a group each, so a later one
    # neither cancels a run in progress nor replaces one that still waits.
    on_master = [
        group(name=name, ref="refs/heads/master", run=str(run))
        for run, name in enumerate(["push", "push", "schedule", "workflow_dispatch"])
    ]
    assert len(set(on_master)) == 4
    assert group(run="1") == group(run="2")
    assert group(ref="refs/pull/7/merge") != group(ref="refs/pull/8/merge")
    # The label ends the run in progress; an event that says nothing about it does not.
    on = {"action": "labeled", "label": "lands-in-batch"}
    assert group(run="1") == group(run="2", **on)
    for other in ({"label": "x"}, {"state": "closed"}, {"branch": "claude/batch-1"}):
        assert group(run="1") != group(run="2", **on | other)


@pytest.mark.parametrize(
    "kw, runs",
    [
        ({}, True),
        ({"labels": ["lands-in-batch"]}, False),
        ({"labels": ["lands-in-batch"], "branch": "claude/batch-1"}, True),
        ({"action": "labeled", "label": "lands-in-batch"}, False),
        ({"action": "unlabeled", "label": "lands-in-batch"}, True),
        ({"action": "unlabeled", "label": "x"}, False),
        ({"name": "push", "labels": ["lands-in-batch"]}, True),
    ],
)
def test_the_label_skips_the_run_of_a_pr_that_is_no_batch(kw, runs):
    assert evaluate(JOBS["changes"]["if"], event(**kw)) is runs


def test_a_skipped_run_gives_no_backend_check_that_ran():
    for result in ("success", "failure", "skipped"):
        context = {"needs.changes.result": result}
        want = result != "skipped"
        assert evaluate(JOBS["gui-backend"]["if"], context) is want
