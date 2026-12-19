"""Study harness issue 01: the harness run skeleton on eh_site.

`start_task(run=...)` (task file version 3), the profile schema
(`services/run_profiles.py`), typed gates over native facts
(`services/run_gates.py`), step-by-step mode only. Real project and real
solve queue, ordinary dispatch seam; no provider calls."""

# ruff: noqa: F811 -- imported pytest fixtures
import contextlib
import copy
import importlib
import json

import pytest
from services import (
    assistant_tasks as tasks,
    chat_tools,
    flow_service,
    run_gates,
    run_profiles,
)
from tests.test_assistant_tasks_study_brief import (  # noqa: F401
    baseline,
    dispatch,
    edit,
    helpers_state,
    refused,
    session,
    stored,
    tool_result,
    wait_until,
)

RUN = {"profile": "eh_site@1", "mode": "stepwise"}
BRIEF = {"objective": "Size the own site supply through 2035.", "cards": ["capacity"]}


def without_eh_study(profile):
    """eh_site@1 without issue 07 B2's Energy Hub study and rules: the
    baseline network is no Energy Hub site, so its readiness, its study and
    the LOLE loop never pass there. `tests/test_harness_run_eh.py` drives the
    shipped profile."""
    stages = {
        **profile["stages"],
        **{
            k: copy.deepcopy(run_profiles.GENERIC[k])
            for k in ("input_gate", "solve", "result_gate")
        },
    }
    return {k: v for k, v in {**profile, "stages": stages}.items() if k != "eh_study"}


@pytest.fixture
def site(baseline, monkeypatch):
    """The baseline project, stamped as an eh_site project (its template file).
    The run mechanics run on eh_site@1 without its EH study (`without_eh_study`)."""
    monkeypatch.setitem(
        run_profiles.PROFILES, "eh_site@1", without_eh_study(run_profiles.EH_SITE)
    )
    _, project_id, root = baseline
    (root / flow_service.TEMPLATE_FILE).write_text(
        json.dumps({"id": "eh_site", "site_type": "industrial"})
    )
    return project_id, root


def start(request_id="run-1", **kwargs):
    return chat_tools.start_task(
        title="Own site study",
        steps=[],
        request_id=request_id,
        brief=kwargs.pop("brief", BRIEF),
        run=kwargs.pop("run", RUN),
        **kwargs,
    )


def explore_turn(root, task):
    """The runner's explore turn (issue 06), its model proposing no case."""
    from harness import runner as harness_runner
    from tests.test_harness_run_loops import Script, say
    from tests.test_harness_runner import settle, task_path

    settle(
        harness_runner.Runner(
            "a", agent_provider=Script(say("No case is worth a fork here."))
        ),
        task_path(root, task),
        task["task_id"],
        lambda r: (
            ((r["run"].get("explore") or {}).get("turn") is not None)
            or r["run"]["stage"] != "explore"
        ),
    )


def native_steps(monkeypatch, root, task):
    """Issue 07: the report job and the hand-off are the runner's own steps,
    never a chat call: tick the runner (a fake report provider) until each
    native step settled."""
    from harness import runner as harness_runner
    from routers import report_jobs
    from services.llm_fake import FakeProvider
    from tests.test_harness_runner import settle, task_path
    from tests.test_report_job import _PROFILE

    monkeypatch.setattr(report_jobs, "_resolve_profile", lambda: _PROFILE)
    from services.llm_provider import ProviderError

    # Every section's prose send fails: the report stays code-only, and is saved.
    monkeypatch.setattr(
        report_jobs,
        "_provider_or_400",
        lambda profile: FakeProvider(
            [ProviderError("rate_limited", "not in this test")] * 60
        ),
    )
    settle(
        harness_runner.Runner("a"),
        task_path(root, task),
        task["task_id"],
        lambda r: (
            r["run"]["status"] != "running"
            or not any(
                s.get("native") and s["status"] != "completed" for s in r["steps"]
            )
        ),
    )


def drive(session, monkeypatch, task, root, limit=20):
    """Run the plan as the chat turn does: each next_step as an ordinary
    offered call, the user's Continue at each card pause, waits on jobs."""
    carded = []
    for _ in range(limit):
        view = tasks.get_task(task["task_id"])
        if view["status"] == "paused_at_card":
            tasks.continue_at_card(session, task["task_id"])
            continue
        step = view.get("next_step")
        if (
            step is None
            and (view.get("run") or {}).get("stage") == "explore"
            and view["status"] not in ("completed", "needs_review")
        ):
            explore_turn(
                root, task
            )  # issue 06: the stage's one agent turn is the runner's
            continue
        if view["status"] in ("completed", "needs_review") or step is None:
            return view, carded
        if step.get("native"):
            native_steps(monkeypatch, root, task)
            continue
        frames, _ = dispatch(session, monkeypatch, step["tool"], step["args"])
        assert not [p for e, p in frames if e == "tool_error"], frames
        if [p for e, p in frames if e == "tool_pending_confirmation"]:
            carded.append(step["tool"])
        assert wait_until(
            lambda: all(
                s["status"] != "waiting" for s in stored(root, task["task_id"])["steps"]
            )
        )
    raise AssertionError("the run did not settle")


def stages(view):
    return {s["stage"]: s for s in view["run"]["stages"]}


# ── The tracer bullet ────────────────────────────────────────────────────────


def test_eh_site_run_reaches_handoff_step_by_step_with_every_run_carded(
    session, site, monkeypatch
):
    project_id, root = site
    task = start()
    assert (
        task["run"]["stage"] == "inputs"
        and task["next_step"]["tool"] == "get_weather_choice"
    )
    assert task["next_step"]["args"] == {"project_id": project_id}
    view, carded = drive(session, monkeypatch, task, root)
    assert view["status"] == "completed" and view["run"]["status"] == "completed", view
    assert carded == [
        "solve_queue_enqueue"
    ]  # COP-1: the run step has its card; reads run without one
    by = stages(view)
    for name in (
        "intake",
        "setup",
        "inputs",
        "input_gate",
        "solve",
        "result_gate",
        "explore",
        "report",
        "handoff",
    ):
        assert by[name]["status"] == "passed", by[name]
    assert {
        s for s in by if by[s]["status"] == "skipped"
    } == set()  # issue 06 explores; issue 07 reports
    gate = {r["rule"]: r for r in by["input_gate"]["gate"]}
    assert gate["in.validate.errors"] == {
        "rule": "in.validate.errors",
        "verdict": "pass",
        "fact": "validate.errors",
        "value": 0,
        "unit": "count",
    }
    assert {r["rule"]: r["value"] for r in by["result_gate"]["gate"]} == {
        "res.solve.status": "optimal",
        "res.fresh": True,
    }
    assert view["run"]["scope"] == "eh_site:industrial"
    record = stored(root, task["task_id"])
    assert record["version"] == 3 and [s["id"] for s in record["steps"]] == [
        "inputs.1",
        "input_gate.1",
        "input_gate.2",
        "input_gate.3",
        "solve.1",
        "report.1",
        "handoff.1",
    ]
    assert (
        record["run"]["stages"]["input_gate"]["gate"]["rules"][0]["facts"][0]["source"]
        == "services.chat_tools.validate_network:errors"
    )


def test_validation_error_stops_at_the_input_gate_and_enqueues_no_solve(
    session, site, monkeypatch
):
    from services.pypsa_service import PyPSAService

    _, root = site
    PyPSAService.get_network().generators.at["G1", "bus"] = (
        "nowhere"  # a dangling bus: a validation error
    )
    task = start("run-invalid")
    view, carded = drive(session, monkeypatch, task, root)
    assert view["status"] == "needs_review" and view["run"]["status"] == "needs_user"
    assert view["run"]["stage"] == "input_gate" and "next_step" not in view
    gate = {r["rule"]: r for r in stages(view)["input_gate"]["gate"]}
    assert (
        gate["in.validate.errors"]["verdict"] == "fail"
        and gate["in.validate.errors"]["value"] >= 1
    )
    assert (
        stages(view)["input_gate"]["status"] == "failed"
        and stages(view)["solve"]["status"] == "pending"
    )
    assert carded == [] and not any(
        s["tool"] == "solve_queue_enqueue"
        for s in stored(root, task["task_id"])["steps"]
    )


def test_a_reader_that_raises_is_not_evaluated_and_fails_a_block_rule(
    session, site, monkeypatch
):
    def broken(env):
        raise RuntimeError("reader down")

    fact = run_gates.FACTS["validate.errors"]
    monkeypatch.setitem(
        run_gates.FACTS,
        "validate.errors",
        run_gates.Fact(fact.reads, fact.key, fact.unit, broken),
    )
    _, root = site
    view, _ = drive(session, monkeypatch, start("run-raise"), root)
    gate = {r["rule"]: r for r in stages(view)["input_gate"]["gate"]}
    assert (
        gate["in.validate.errors"]["verdict"] == "not_evaluated"
        and "RuntimeError" in gate["in.validate.errors"]["reason"]
    )
    assert (
        view["run"]["status"] == "needs_user"
        and stages(view)["input_gate"]["status"] == "failed"
    )


@pytest.mark.parametrize("value", [None, float("nan")])
def test_a_fact_reading_none_or_nan_fails_its_rule(value, monkeypatch):
    rule = run_gates.check_rule(
        {
            "id": "r",
            "fact": "validate.errors",
            "op": "le",
            "value": 0,
            "severity": "block",
            "basis": "x",
        }
    )
    fact = run_gates.FACTS["validate.errors"]
    monkeypatch.setitem(
        run_gates.FACTS,
        "validate.errors",
        run_gates.Fact(fact.reads, fact.key, fact.unit, lambda env: value),
    )
    env = run_gates.Env(task={}, ctx=None, project=None, project_dir=None)
    results = run_gates.evaluate([rule], env)
    assert results[0]["verdict"] == "not_evaluated" and not run_gates.passed(results)
    warn = run_gates.evaluate([{**rule, "severity": "warn"}], env)
    assert (
        warn[0]["verdict"] == "not_evaluated"
    )  # listed as not evaluated, never a pass


def test_sc12_resolve_task_step_cannot_pass_a_gate(session, site, monkeypatch):
    from services.pypsa_service import PyPSAService

    _, root = site
    PyPSAService.get_network().generators.at["G1", "bus"] = "nowhere"
    task = start("run-sc12")
    drive(session, monkeypatch, task, root)
    before = stored(root, task["task_id"])["run"]
    refused(
        "task_resolution_not_needed",
        tasks.resolve_task_step,
        task["task_id"],
        "completed",
        result={"verdict": "pass", "validate.errors": 0, "run": {"status": "running"}},
    )
    assert stored(root, task["task_id"])["run"] == before
    with pytest.raises(TypeError):  # no argument writes the run block
        chat_tools.start_task(
            title="x",
            steps=[],
            request_id="y",
            brief=BRIEF,
            run=RUN,
            gate={"passed": True},
        )


def test_sc12_a_reconciled_step_still_meets_its_gate_from_native_facts(
    session, site, monkeypatch
):
    """The step completes from its own native evidence; the gate then reads
    the network, not anything the caller said."""
    from services.pypsa_service import PyPSAService

    _, root = site
    task = start("run-sc12-native")
    assert tasks.get_task(task["task_id"])["next_step"]["tool"] == "get_weather_choice"
    ticket = tasks.begin_step(session, "get_weather_choice", task["next_step"]["args"])
    tasks.finish_step(ticket, error="timed out")  # a read: failed, retryable
    PyPSAService.get_network().generators.at["G1", "bus"] = "nowhere"
    tasks._late_receipt(tasks._path(task["task_id"])[0], ticket, {"ok": True})
    view = tasks.resolve_task_step(
        task["task_id"], "completed", result={"validate.errors": 0}
    )
    assert (
        view["run"]["stage"] == "input_gate"
    )  # the inputs gate passed; the next gate waits on its steps


def test_cancel_stops_the_run(session, site):
    task = start("run-cancel")
    view = tasks.cancel_task(task["task_id"])
    assert view["status"] == "cancelled" and view["run"]["status"] == "cancelled"


def test_same_request_is_idempotent_and_a_different_run_conflicts(session, site):
    first = start("run-same")
    assert start("run-same")["task_id"] == first["task_id"]
    refused(
        "task_request_conflict",
        start,
        "run-same",
        brief={**BRIEF, "objective": "Another goal."},
    )


def test_wrong_template_stops_at_setup(session, baseline, monkeypatch):
    _, _, root = baseline
    (root / flow_service.TEMPLATE_FILE).write_text(json.dumps({"id": "eh_datacenter"}))
    view = start("run-dc")
    assert view["run"]["stage"] == "setup" and view["run"]["status"] == "needs_user"
    gate = {r["rule"]: r for r in stages(view)["setup"]["gate"]}
    assert (
        gate["set.project.template"]["verdict"] == "fail"
        and gate["set.project.template"]["value"] == "eh_datacenter"
    )


# ── start_task admission ─────────────────────────────────────────────────────


def test_run_admission_refusals(session, site):
    refused(
        "invalid_task", start, "a", run={"profile": "eh_site@1", "mode": "envelope"}
    )
    refused("invalid_task", start, "b", run={"profile": "nope@1", "mode": "stepwise"})
    refused("invalid_task", start, "c", run={"profile": "eh_site@1"})
    refused(
        "invalid_brief",
        start,
        "d",
        brief={**BRIEF, "phases": [{"card": "capacity", "steps": ["s"]}]},
    )
    refused("invalid_brief", start, "e", brief=None)
    refused(
        "invalid_task",
        chat_tools.start_task,
        title="t",
        request_id="f",
        brief=BRIEF,
        run=RUN,
        steps=[{"id": "s", "tool": "validate_network", "args": {}}],
    )


def test_version_1_and_2_files_read_unchanged(session, site):
    from tests.test_assistant_tasks_study_brief import brief, reads

    _, root = site
    plain = chat_tools.start_task(title="Checks", steps=reads(2), request_id="v1")
    briefed = chat_tools.start_task(
        title="Brief", steps=reads(2), request_id="v2", brief=brief(reads(2))
    )
    for task, version in ((plain, 1), (briefed, 2)):
        record = stored(root, task["task_id"])
        assert record["version"] == version and "run" not in record
        view = tasks.get_task(task["task_id"])
        assert "run" not in view and view["next_step"]["id"] == "s0"
    assert set(tasks.get_task(briefed["task_id"])["brief"]) == {
        "objective",
        "cards",
        "cases",
        "phase",
        "phases",
    }


def big(stages):
    profile = copy.deepcopy(run_profiles.EH_SITE)
    profile.pop(
        "explore", None
    )  # issue 06: only a profile with an explore stage names levers
    profile["stages"] = {
        name: {
            "actions": [{"tool": "validate_network", "args": {}}] * count,
            "rules": run_profiles.GENERIC[name].get("rules", []),
        }
        for name, count in stages.items()
    }
    return profile


def test_step_limit_is_per_stage(session, site, monkeypatch):
    monkeypatch.setitem(run_profiles.PROFILES, "big@1", big({"inputs": 25}))
    refused("invalid_task", start, "big", run={"profile": "big@1", "mode": "stepwise"})
    run_profiles.load(
        big({"inputs": 10, "input_gate": 10, "handoff": 10})
    )  # 3 stages × 10 steps
    monkeypatch.setitem(
        run_profiles.PROFILES,
        "long@1",
        big({"inputs": 10, "input_gate": 10, "handoff": 10}),
    )
    assert (
        start("long", run={"profile": "long@1", "mode": "stepwise"})["run"]["stage"]
        == "inputs"
    )


# ── Profile load (B4, §6.0) ──────────────────────────────────────────────────


def with_rule(**rule):
    profile = copy.deepcopy(run_profiles.EH_SITE)
    profile["stages"]["handoff"] = {
        "actions": [],
        "rules": [
            {
                "id": "h",
                "fact": "validate.errors",
                "op": "eq",
                "value": 0,
                "severity": "block",
                "basis": "x",
                **rule,
            }
        ],
    }
    return profile


def test_the_fact_registry_is_closed_and_versioned():
    assert run_gates.FACTS_VERSION == 1
    with pytest.raises(run_profiles.ProfileError, match="unknown fact"):
        run_profiles.load(with_rule(fact="kpi.made_up"))
    with pytest.raises(run_profiles.ProfileError, match="wildcard"):
        run_profiles.load(with_rule(fact="validate.*"))
    with pytest.raises(run_profiles.ProfileError, match="unit"):
        run_profiles.load(with_rule(unit="MW"))
    with pytest.raises(run_profiles.ProfileError):
        run_profiles.load(with_rule(op="roughly"))


@pytest.mark.parametrize(
    "entry",
    [
        {"component": "grid_code", "attr": "voltage_limit_pu"},
        {"component": "site", "attr": "grid_code_thd_limit"},
        {"component": "goal", "attr": "target_lole_h"},
        {"component": "site", "attr": "it_load"},
        {"component": "Load", "attr": "p_set"},
    ],
)
def test_a_never_tunable_attr_is_refused_at_load(entry):
    profile = copy.deepcopy(run_profiles.EH_SITE)
    profile["tunable"] = [*profile["tunable"], entry]
    with pytest.raises(run_profiles.ProfileError, match="never tunable"):
        run_profiles.load(profile)


@pytest.mark.parametrize(
    "stage, rules",
    [
        ("input_gate", []),  # drops every core input rule
        (
            "result_gate",
            [
                {**run_profiles.CORE_RESULT_RULES[0], "value": "feasible"},
                run_profiles.CORE_RESULT_RULES[1],
            ],
        ),
        (
            "input_gate",
            [{**r, "severity": "warn"} for r in run_profiles.CORE_INPUT_RULES],
        ),  # loosened to warn
        ("solve", []),
    ],
)
def test_a_profile_cannot_drop_or_loosen_an_inherited_rule(stage, rules):
    profile = copy.deepcopy(run_profiles.EH_SITE)
    profile["stages"][stage] = {
        "skip": "Not needed here."
    }  # skipping a gate is dropping its rules
    with pytest.raises(run_profiles.ProfileError, match="inherited"):
        run_profiles.load(profile)
    profile["stages"][stage] = {**run_profiles.GENERIC[stage], "rules": rules}
    with pytest.raises(run_profiles.ProfileError, match="inherited"):
        run_profiles.load(profile)
    extra = {
        "id": "in.extra",
        "fact": "validate.errors",
        "op": "le",
        "value": 0,
        "severity": "block",
        "basis": "x",
    }
    profile["stages"][stage] = {
        **run_profiles.GENERIC[stage],
        "rules": [*run_profiles.GENERIC[stage]["rules"], extra],
    }
    run_profiles.load(profile)  # adding a rule is allowed


def test_a_stage_tool_without_its_bound_context_test_is_refused():
    profile = copy.deepcopy(run_profiles.EH_SITE)
    profile["stages"]["inputs"] = {
        "actions": [{"tool": "fetch_site_context", "args": {}}],
        "rules": [],
    }
    with pytest.raises(run_profiles.ProfileError, match="run.s own project"):
        run_profiles.load(profile)


def test_eh_site_card_scope_is_read_from_flow_scope():
    from services import flow_scope

    hospital = run_profiles.scope_for({"id": "eh_site", "site_type": "hospital"})
    assert hospital["preset"] == "eh_site:hospital"
    assert hospital["cards"] == {
        k: list(v) for k, v in flow_scope.SITE_TYPE_PRESETS["hospital"].items()
    }


# ── Each rule names what it reads; a renamed row fails here ─────────────────


def test_every_fact_names_a_reader_that_exists_and_returns_its_key(
    session, site, monkeypatch
):
    for name, fact in run_gates.FACTS.items():
        if fact.reads.startswith("task."):
            continue
        module, function = fact.reads.rsplit(".", 1)
        assert callable(getattr(importlib.import_module(module), function)), name
    from services import workflow_tools

    project_id, root = site
    assert "errors" in chat_tools.validate_network()
    assert "ready" in workflow_tools.project_readiness(project_id)
    assert "islands_without_generation" in chat_tools.diagnose_network()
    assert "results_current" in workflow_tools.solve_freshness()
    assert flow_service.read_template(root)["id"] == "eh_site"
    rules = [
        r
        for stage in run_profiles.resolve("eh_site@1")["stages"].values()
        for r in stage.get("rules", [])
    ]
    assert rules and all(
        r["reads"]
        == run_gates.FACTS[r["fact"]].reads + ":" + run_gates.FACTS[r["fact"]].key
        for r in rules
    )


def test_solve_facts_read_the_queue_jobs_status_and_condition(
    session, site, monkeypatch
):
    _, root = site
    task = start("run-keys")
    drive(session, monkeypatch, task, root)
    record = stored(root, task["task_id"])
    from services import project_registry

    with chat_tools._acting() as (db, user):
        project = project_registry.resolve_project(db, user, record["project_id"])
        job = run_gates._solve_job(
            run_gates.Env(task=record, ctx=None, project=project, project_dir=root)
        )
        assert job["project_key"] == project_registry.registry_key(
            project
        )  # the run's project's job, by its stored id
    assert {"status", "condition"} <= set(job) and job["id"] == next(
        s for s in record["steps"] if s["id"] == "solve.1"
    )["job"]["job_id"]


# ── §6.6 bound-context sweep ─────────────────────────────────────────────────


@contextlib.contextmanager
def foreground(network):
    """Another project in the foreground: a request context with no turn
    cell, as the runner's thread sees the process."""
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.build_context()
    ctx.network = network
    cell = PyPSAService._turn_cell.set(None)
    token = PyPSAService.bind_request_context(ctx)
    try:
        yield ctx
    finally:
        PyPSAService.reset_request_context(token)
        PyPSAService._turn_cell.reset(cell)


def two_buses():
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "F1")
    n.add("Bus", "F2")
    return n


def enqueued_for(queued, project_id):
    """The job record's project is the run's (the §6.6 solve-path row)."""
    from routers.solve_queue import _visible_job_or_404
    from services import project_registry

    with chat_tools._acting() as (db, user):
        job = _visible_job_or_404(
            db, user, str(queued.get("job_id") or queued.get("id"))
        )
        return job["project_key"] == project_registry.registry_key(
            project_registry.resolve_project(db, user, project_id)
        )


def _report_reads_the_run_project(run_ctx, project_id, monkeypatch):
    """Issue 07 (GK B C6): the report the run starts reads the run's project's
    evidence, not the foreground's: the route's evidence read sees the run's
    project. The read is stopped there (nothing is started)."""
    from fastapi import HTTPException
    from routers import report_jobs
    from services.pypsa_service import PyPSAService
    from services.study.runner import _on_ctx

    seen = []

    def evidence_for(
        project,
    ):  # the project the route resolved, and the network it would read
        seen.append(
            (str(project.uuid), str(PyPSAService.get_active_context().project_uuid))
        )
        raise HTTPException(
            400, {"error_kind": "no_evidence", "message": "stopped by the test"}
        )

    monkeypatch.setattr(report_jobs, "_provider_or_400", lambda profile: object())
    monkeypatch.setattr(report_jobs, "_resolve_profile", lambda: object())
    monkeypatch.setattr(report_jobs, "_evidence_for", evidence_for)
    try:
        _on_ctx(run_ctx, chat_tools.generate_report)
    except HTTPException:
        pass
    return seen == [(str(project_id), str(project_id))]


def _eh_study_reads_the_run_project(run_ctx, project_id, monkeypatch):
    """Issue 07 B2 (GK B C6): the run's EH study starts on the run's project,
    not the foreground's. The start is stopped at the runner (nothing runs)."""
    from services.adequacy import eh_study_runner
    from services.pypsa_service import PyPSAService
    from services.study.runner import _on_ctx

    seen = []

    def start(body, **kwargs):
        seen.append(str(PyPSAService.get_active_context().project_uuid))
        return {"status": "running"}

    monkeypatch.setattr(eh_study_runner, "start_eh_study", start)
    from routers import results  # the sweep's own queued solve may still hold the mesh

    monkeypatch.setattr(results, "_refuse_if_mesh_busy", lambda study: None)
    _on_ctx(run_ctx, chat_tools.run_eh_study)
    return seen == [str(project_id)]


def _solver_config_writes_the_run_project(run_ctx, front):
    """Study harness 15 (SH15-PF-1): grid_only's setup switches Load flow on in the run's
    project's solver config, a merge of that one key; the foreground's config is untouched."""
    from services.study.runner import _on_ctx

    run_ctx.solver_state[
        "solver_config"
    ].voll = 1234.0  # a non-default value the merge must keep
    run_cfg = run_ctx.solver_state["solver_config"]
    voll, was_front = (
        run_cfg.voll,
        front.solver_state["solver_config"].run_ac_pf_after_lopf,
    )
    assert run_cfg.run_ac_pf_after_lopf is False
    _on_ctx(run_ctx, chat_tools.update_solver_config, {"run_ac_pf_after_lopf": True})
    after = run_ctx.solver_state["solver_config"]
    return (
        after.run_ac_pf_after_lopf is True
        and after.voll == voll == 1234.0
        and front.solver_state["solver_config"].run_ac_pf_after_lopf is was_front
    )


def _case_tools_read_the_run_project(run_ctx, monkeypatch):
    """Study harness 14 (GK B (52) I1, #875): the investment case starts on the run's project, not the
    foreground's, and `solve_ppa_price` reads the run's own network; neither takes a project argument.
    The start and the dispatch check are stopped (nothing runs)."""
    import inspect

    from routers import results
    from services.pypsa_service import PyPSAService
    from services.study.runner import _on_ctx

    seen = {}

    def start(
        body=None, user=None
    ):  # the handler's signature (viewer-role 02 added `user`)
        seen["start"] = str(PyPSAService.get_active_context().project_uuid)
        return {"status": "running"}

    def not_solved(n):
        seen["ppa"] = str(PyPSAService.get_active_context().project_uuid)
        return False

    monkeypatch.setattr(
        results, "post_investment_case", start
    )  # the tool imports it at call time
    monkeypatch.setattr(results, "_dispatch_ready", not_solved)
    monkeypatch.setattr(results, "_study_mesh_blocker", lambda tool: None)
    _on_ctx(run_ctx, chat_tools.run_investment_case)
    with pytest.raises(Exception):  # the unsolved network is refused after it was read
        _on_ctx(run_ctx, chat_tools.solve_ppa_price, 0.08, 25)
    names = {
        p
        for tool in (chat_tools.run_investment_case, chat_tools.solve_ppa_price)
        for p in inspect.signature(tool).parameters
    }
    uuid = str(run_ctx.project_uuid)
    no_project_arg = not any("project" in p for p in names)
    return {
        "run_investment_case": seen.get("start") == uuid and no_project_arg,
        "solve_ppa_price": seen.get("ppa") == uuid and no_project_arg,
    }


def _scene_apply_on_the_run_project(run_ctx, root):
    """SC-07 S3 (GK B G7, N7): a 3D site apply on the run's bound context
    commits the run's project's scene; the foreground project has none. The
    prepare is setup here: a profile never lists the apply (N2)."""
    from services import site_service
    from services.site_scene import proposals, store
    from services.study.runner import _on_ctx
    from tests.test_sc07_scene_tools import BOX, SITE

    proposals.clear()
    site_service.write_sites(root, {"version": 1, "sites": [copy.deepcopy(SITE)]})
    store.adopt(
        root,
        "campus",
        store.legacy_site_digest(site_service.read_sites(root), "campus"),
    )
    prep = _on_ctx(
        run_ctx,
        chat_tools.site_scene_prepare,
        "campus",
        "generate_native",
        1,
        {"greenfield": [BOX]},
    )
    out = _on_ctx(run_ctx, chat_tools.site_scene_apply, **prep["apply_with"]["args"])
    proposals.clear()
    return (
        out["receipt"]["revision"] == 2
        and store.read_scene(root, "campus")["revision"] == 2
    )


def test_each_stage_tool_resolves_the_project_through_the_bound_context(
    session, site, monkeypatch
):
    """With another network in the foreground, each tool of the eh_site stage
    subsets, run on the run's bound context, reads the run's project (§6.6)."""
    from services import workflow_tools
    from services.pypsa_service import PyPSAService
    from services.study.runner import _on_ctx

    project_id, _ = site
    run_ctx = PyPSAService.get_active_context()
    run_ctx.network.generators.at["G1", "bus"] = (
        "nowhere"  # only the run's project has this error
    )
    # Issue 07: the hand-off's native read-back is the harness's own code on the run's context, not a tool.
    tools = {
        a["tool"]
        for stage in run_profiles.load(run_profiles.EH_SITE)["stages"].values()
        for a in stage.get("actions", [])
        if a.get("native") != "handoff"
    }  # as shipped, with its EH study (`site` runs without it)
    assert tools <= run_profiles.BOUND_CONTEXT_TOOLS
    from services import upload_service

    demand = upload_service.add_upload(  # issue 21c: the planned write's upload, in the run's project
        PyPSAService.get_loaded_project(),
        b"time,mw\n2026-01-01 00:00,7.5\n2026-01-01 01:00,9.0\n",
        "demand.csv",
        "text/csv",
        project_dir=site[1],
    ).file_id
    with foreground(two_buses()) as front:
        assert PyPSAService.get_network() is front.network
        assert (
            chat_tools.diagnose_network()["bus_count"] == 2
            and chat_tools.validate_network()["errors"] == 0
        )
        seen = {
            "validate_network": _on_ctx(run_ctx, chat_tools.validate_network)["errors"]
            >= 1,
            "diagnose_network": _on_ctx(run_ctx, chat_tools.diagnose_network)[
                "bus_count"
            ]
            == 1,
            "project_readiness": _on_ctx(run_ctx, workflow_tools.project_readiness)[
                "name"
            ]
            == "Tool Baseline"
            and _on_ctx(run_ctx, workflow_tools.project_readiness)["ready"] is False,
            "get_weather_choice": isinstance(
                _on_ctx(run_ctx, chat_tools.get_weather_choice, project_id), dict
            ),
            "solve_queue_enqueue": enqueued_for(
                _on_ctx(run_ctx, chat_tools.solve_queue_enqueue, project_id), project_id
            ),
            "apply_demand_from_excel": _on_ctx(
                run_ctx, chat_tools.apply_demand_from_excel, demand, "time", "mw", "L1"
            )["applied"]
            and "L1" not in front.network.loads_t.p_set.columns
            and list(run_ctx.network.loads_t.p_set["L1"]) == [7.5, 9.0]
            and ("loads", "p_set", "L1") in run_ctx.user_ts,
            "generate_report": _report_reads_the_run_project(
                run_ctx, project_id, monkeypatch
            ),
            "run_eh_study": _eh_study_reads_the_run_project(
                run_ctx, project_id, monkeypatch
            ),
            **_case_tools_read_the_run_project(run_ctx, monkeypatch),
            "site_scene_apply": _scene_apply_on_the_run_project(run_ctx, site[1]),
            "update_solver_config": _solver_config_writes_the_run_project(
                run_ctx, front
            ),
        }
        assert (
            PyPSAService.get_network() is front.network
        )  # the foreground is untouched
    assert seen == {tool: True for tool in run_profiles.BOUND_CONTEXT_TOOLS}


# ── The assistant inventory: no new catalogue tool ──────────────────────────


def test_no_new_catalogue_tool():
    from harness.catalogue import TOOLS

    start_task = next(t for t in TOOLS if t["name"] == "start_task")
    schema = start_task.get("input_schema") or start_task.get("parameters")
    # Issue 07 B3b (GK B (33) P6): new runs are offered eh_site@2 only; every offered profile is a known one.
    assert set(schema["properties"]["run"]["properties"]["profile"]["enum"]) <= set(
        run_profiles.PROFILES
    )
    assert not any(
        t["name"].startswith(("run_profile", "harness_run", "evaluate_gate"))
        for t in TOOLS
    )


# ── GK B conditions on the plan ──────────────────────────────────────────────


def until_paused_at_solve(session, monkeypatch, task, root):
    for _ in range(10):
        view = tasks.get_task(task["task_id"])
        if view["status"] == "paused_at_card":
            assert view["paused_at_card"] == "solve"
            return view
        step = view["next_step"]
        dispatch(session, monkeypatch, step["tool"], step["args"])
    raise AssertionError("the run never reached the solve card")


def test_b1_an_edit_after_the_input_gate_rechecks_it_before_the_solve(
    session, site, monkeypatch
):
    from services.pypsa_service import PyPSAService

    _, root = site
    task = start("run-b1")
    view = until_paused_at_solve(session, monkeypatch, task, root)
    assert stages(view)["input_gate"]["status"] == "passed"
    PyPSAService.get_network().generators.at["G1", "bus"] = (
        "nowhere"  # an edit during the pause
    )
    tasks.continue_at_card(session, task["task_id"])
    record = stored(root, task["task_id"])
    assert not any(
        s["id"].startswith("solve.") for s in record["steps"]
    )  # nothing to enqueue
    gate = record["run"]["stages"]["input_gate"]
    assert (
        gate["status"] == "failed"
        and gate["attempts"] == 2
        and record["run"]["status"] == "needs_user"
    )
    verdicts = {
        r["rule"]: (r["verdict"], r["facts"][0]["value"]) for r in gate["gate"]["rules"]
    }
    assert (
        verdicts["in.validate.errors"][0] == "fail"
        and verdicts["in.validate.errors"][1] >= 1
    )
    assert (
        tasks.begin_step(session, "solve_queue_enqueue", {"project_id": site[0]})
        is None
    )  # no plan step
    # The user fixes it; resume checks the same gate again and re-enters the solve stage.
    PyPSAService.get_network().generators.at["G1", "bus"] = "B1"
    view = tasks.resume_task(task["task_id"])
    assert (
        stages(view)["input_gate"]["status"] == "passed"
        and view["status"] == "paused_at_card"
    )
    refused(
        "task_pause_needs_user", tasks.resume_task, task["task_id"]
    )  # refused while the card waits
    assert [
        s["id"]
        for s in stored(root, task["task_id"])["steps"]
        if s["id"].startswith("solve.")
    ] == ["solve.1"]


def test_b1_a_gate_whose_inputs_change_while_it_reads_is_not_evaluated(
    session, site, monkeypatch
):
    from services.pypsa_service import PyPSAService

    real = run_gates._validate

    def editing(env):
        value = real(env)
        PyPSAService.get_network().generators.at["G1", "marginal_cost"] = 99.0
        return value

    monkeypatch.setitem(
        run_gates.FACTS,
        "validate.errors",
        run_gates.Fact(
            "services.chat_tools.validate_network", "errors", "count", editing
        ),
    )
    ctx = PyPSAService.get_active_context()
    task = {"project_id": str(ctx.project_uuid), "steps": []}
    gate = tasks._gate_now(task, run_profiles.CORE_INPUT_RULES, ctx)
    assert not gate["passed"] and {r["reason"] for r in gate["rules"]} == {
        "inputs changed during evaluation"
    }


def test_b2_the_gate_reads_the_context_it_is_given_and_only_the_runs_project(
    session, site
):
    """Foreground B has a validation error, the run's project A is clean."""
    import pypsa
    from services.pypsa_service import PyPSAService

    ctx_a = PyPSAService.get_active_context()
    task = {"project_id": str(ctx_a.project_uuid), "steps": []}
    assert task["project_id"] == site[0]
    rules = [run_gates.check_rule(r) for r in run_profiles.CORE_INPUT_RULES]
    broken = pypsa.Network()
    broken.add("Bus", "X")
    broken.add("Generator", "g", bus="nowhere")
    with foreground(broken) as ctx_b:
        assert (
            chat_tools.validate_network()["errors"] >= 1
        )  # the foreground's own error
        assert tasks._gate_now(task, rules, ctx_a)["passed"] is True
        reverse = tasks._gate_now(task, rules, ctx_b)
    assert reverse["passed"] is False
    assert {r["reason"] for r in reverse["rules"]} == {
        "the context is not the run's project"
    }


def test_racing_evaluations_advance_once(session, site, monkeypatch):
    """finish_step and get_task evaluating the same gate: one stage advance,
    one materialisation of the next stage's steps."""
    _, root = site
    task = start("run-race")
    path = tasks._path(task["task_id"])[0]
    real, raced = run_gates.gate, []

    def racing(rules, env):
        if not raced and rules and rules[0]["id"] == "in.validate.errors":
            raced.append(True)
            tasks._advance_run(path)  # get_task's evaluation lands first
            return {
                **real(rules, env),
                "stale": True,
            }  # the outer, now stale, evaluation
        return real(rules, env)

    monkeypatch.setattr(run_gates, "gate", racing)
    until_paused_at_solve(session, monkeypatch, task, root)
    record = stored(root, task["task_id"])
    assert raced and record["run"]["stages"]["input_gate"]["attempts"] == 1
    assert (
        "stale" not in record["run"]["stages"]["input_gate"]["gate"]
    )  # the stale write never landed
    assert [s["id"] for s in record["steps"] if s["id"].startswith("solve.")] == [
        "solve.1"
    ]


def test_get_task_writes_the_run_block_only_for_a_caller_who_may_edit(
    session, site, monkeypatch
):
    from fastapi import HTTPException
    import routers.projects

    _, root = site
    task = start("run-lock")
    assert task["run"]["stage"] == "inputs"

    def locked(db, project, user):
        raise HTTPException(409, {"error_kind": "project_locked", "message": "locked"})

    monkeypatch.setattr(routers.projects, "_check_project_lock", locked)
    view = tasks.get_task(task["task_id"])
    dispatch(session, monkeypatch, view["next_step"]["tool"], view["next_step"]["args"])
    before = stored(root, task["task_id"])
    view = tasks.get_task(task["task_id"])
    assert view["run"]["stage"] == "inputs" and view["run"]["gate_due"] is True
    assert stored(root, task["task_id"]) == before
    monkeypatch.undo()
    assert tasks.get_task(task["task_id"])["run"]["stage"] == "input_gate"


def test_a_profile_version_is_frozen_at_start(session, site, monkeypatch):
    later = copy.deepcopy(run_profiles.EH_SITE)
    later["version"] = 2
    later["stages"]["handoff"] = {
        "actions": [],
        "rules": [
            {
                "id": "h.never",
                "fact": "validate.errors",
                "op": "lt",
                "value": 0,
                "severity": "block",
                "basis": "x",
            }
        ],
    }
    monkeypatch.setitem(run_profiles.PROFILES, "eh_site@2", later)
    _, root = site
    task = start("run-v1")
    view, _ = drive(session, monkeypatch, task, root)
    assert (
        view["run"]["profile"] == "eh_site@1" and view["run"]["status"] == "completed"
    )
    assert [r["rule"] for r in stages(view)["handoff"]["gate"]] == [
        "ho.kpis_read"
    ]  # v1's hand-off, not v2's
    refused(
        "invalid_task",
        start,
        "run-v9",
        run={"profile": "eh_site@9", "mode": "stepwise"},
    )


def test_the_schema_loosening_does_not_reach_ordinary_plans(session, site):
    from tests.test_assistant_tasks_study_brief import reads

    refused("invalid_task", chat_tools.start_task, title="t", steps=[], request_id="p1")
    refused(
        "invalid_brief",
        chat_tools.start_task,
        title="t",
        steps=reads(2),
        request_id="p2",
        brief={"objective": "A goal.", "cards": ["capacity"]},
    )


def test_resume_rechecks_a_failed_gate_from_native_facts_only(
    session, site, monkeypatch
):
    from services.pypsa_service import PyPSAService

    _, root = site
    PyPSAService.get_network().generators.at["G1", "bus"] = "nowhere"
    task = start("run-resume")
    drive(session, monkeypatch, task, root)
    view = tasks.resume_task(task["task_id"])  # still broken: the same gate fails again
    assert stages(view)["input_gate"]["status"] == "failed"
    assert stored(root, task["task_id"])["run"]["stages"]["input_gate"]["attempts"] == 2
    with pytest.raises(TypeError):
        tasks.resume_task(task["task_id"], result={"passed": True})


def test_another_projects_context_never_spends_a_gate(session, site):
    """A run advanced with the foreground of another project writes nothing:
    no not_evaluated gate, no attempt used."""
    _, root = site
    task = start("run-foreign")
    path = tasks._path(task["task_id"])[0]
    before = stored(root, task["task_id"])
    with foreground(two_buses()) as front:
        tasks._advance_run(path, front)
    assert stored(root, task["task_id"]) == before


def test_a_run_report_call_without_a_bound_context_never_reads_the_foreground(
    session, site, monkeypatch, client, session_ctx, api_project
):
    """Issue 07 (GK B C6): a run's generate_report reached with the run's
    context set (`RUN_CONTEXT`) but no request binding, while another project
    is in the foreground, reads the run's project or is refused; it never
    reads the foreground project's evidence."""
    from fastapi import HTTPException
    from routers import report_jobs
    from services import assistant_tasks
    from services.pypsa_service import PyPSAService

    project_id, _ = site
    run_ctx = PyPSAService.get_active_context()
    api_project(
        "Front Site"
    )  # a real project the owner can read, now the session's foreground
    front_ctx = session_ctx(client)
    assert str(front_ctx.project_uuid) != str(project_id) and str(
        run_ctx.project_uuid
    ) == str(project_id)
    seen = []

    def evidence_for(project):
        seen.append(
            {str(project.uuid), str(PyPSAService.get_active_context().project_uuid)}
        )
        raise HTTPException(
            400, {"error_kind": "no_evidence", "message": "stopped by the test"}
        )

    monkeypatch.setattr(report_jobs, "_provider_or_400", lambda profile: object())
    monkeypatch.setattr(report_jobs, "_resolve_profile", lambda: object())
    monkeypatch.setattr(report_jobs, "_evidence_for", evidence_for)
    front_id = str(front_ctx.project_uuid)
    binding = PyPSAService.bind_request_context(
        front_ctx
    )  # the foreground, as the request scope sees it
    token = assistant_tasks.RUN_CONTEXT.set(run_ctx)
    try:
        with pytest.raises(HTTPException) as refused:
            chat_tools.generate_report()
    finally:
        assistant_tasks.RUN_CONTEXT.reset(token)
        PyPSAService.reset_request_context(binding)
    assert all(front_id not in s for s in seen), (seen, front_id)
    if seen:  # it read: the run's project and only it
        assert seen == [{str(project_id)}]
    else:  # it was refused before any read, naming why
        assert refused.value.detail["error_kind"] == "project_changed"


def test_a_run_report_call_whose_run_context_has_no_project_is_refused(
    session, site, monkeypatch
):
    """Issue 07 (GK B NOT OK @b5d23bb7, C6): a run context with no project id
    is refused `project_changed`, even when the active context has none
    either; nothing is read."""
    from types import SimpleNamespace

    from fastapi import HTTPException
    from routers import report_jobs
    from services import assistant_tasks
    from services.pypsa_service import PyPSAService

    def evidence_for(project):
        raise AssertionError("read evidence for a run with no project")

    monkeypatch.setattr(report_jobs, "_evidence_for", evidence_for)
    for active in ("", None):
        monkeypatch.setattr(
            PyPSAService,
            "get_active_context",
            staticmethod(lambda a=active: SimpleNamespace(project_uuid=a)),
        )
        token = assistant_tasks.RUN_CONTEXT.set(SimpleNamespace(project_uuid=active))
        try:
            with pytest.raises(HTTPException) as refused:
                chat_tools.generate_report()
        finally:
            assistant_tasks.RUN_CONTEXT.reset(token)
        assert refused.value.status_code == 409
        assert refused.value.detail["error_kind"] == "project_changed"
