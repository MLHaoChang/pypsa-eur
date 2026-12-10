"""FP-OLD-1 slice B pins: the sites that compare a STORED copy of a solve input fingerprint (a run record, a
task brief, an envelope's chain, a preflight, a study-chain stage, a saved base, a sensitivity case) with the
current inputs of the context it was taken from (`.scratch/fingerprint-recipes/slice-b.md`).

The pattern is `tests/test_input_recipes_sites.py`'s: the stored copy is a v1 digest, then a test-only recipe
goes in front (`newer_recipe`) and moves the newest digest. The site must still read the copy as current, and
an input edit still reads stale where that is cheap to reach."""

# ruff: noqa: F811 -- Imported pytest fixtures are used as test arguments.

from __future__ import annotations

import json
import types
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from services import workflow_tools as W
from services.provenance_graph import runs
from tests.test_input_recipes import fixture_ctx, newer_recipe
from tests.test_input_recipes_sites import V1, active, edit, stamped  # noqa: F401
from tests.test_study_chain_store import IT, PUE, proj  # noqa: F401
from tests.test_workflow_tools import baseline  # noqa: F401
from tests.test_assistant_tasks_study_brief import helpers_state, session  # noqa: F401
from tests.test_harness_envelope import profile  # noqa: F401
from tests.test_harness_run_skeleton import site, start  # noqa: F401
from tests.test_harness_runner import task_path  # noqa: F401
from tests.test_run_intake_grant import _start as _intake_start, host  # noqa: F401


@pytest.fixture(autouse=True)
def _fresh_cache():
    runs._clear_cache_for_tests()
    yield
    runs._clear_cache_for_tests()


# ── services/project_summary.py ───────────────────────────────────────────────


def test_project_summary_latest_run_of_a_v1_solve_is_current(
    stamped, monkeypatch, tmp_path
):
    from services import project_summary, run_evidence

    record = {"run_id": "r1", "status": "completed", "fingerprint": V1[0]}
    monkeypatch.setattr(run_evidence, "_all_records", lambda root, project_id: [record])

    def latest():
        return project_summary.summarise(
            stamped.network,
            solver_config=None,
            project_id="p",
            project_name="p",
            root=tmp_path,
            live_ctx=stamped,
        )["latest_run"]["current"]

    assert latest() is True
    edit(stamped)
    assert latest() is False


@pytest.mark.parametrize("recipes", [1, 2])
def test_project_summary_latest_run_of_unreadable_inputs_is_not_known(
    stamped, monkeypatch, tmp_path, recipes
):
    """GK B: live inputs that cannot be read leave master's `current: None` and its note, never `False`."""
    from services import project_summary, run_evidence

    if recipes == 2:
        newer_recipe(monkeypatch)
    record = {"run_id": "r1", "status": "completed", "fingerprint": V1[0]}
    monkeypatch.setattr(run_evidence, "_all_records", lambda root, project_id: [record])
    monkeypatch.setattr(runs, "_digest_set", lambda c, **k: (None, frozenset()))
    latest = project_summary.summarise(
        stamped.network,
        solver_config=None,
        project_id="p",
        project_name="p",
        root=tmp_path,
        live_ctx=stamped,
    )["latest_run"]
    assert (latest["current"], latest["note"]) == (
        None,
        "Whether these results match the inputs is not known.",
    )


# ── services/assistant_tasks.py ───────────────────────────────────────────────


def _task(fingerprint=V1[0]):
    return {
        "task_id": "t",
        "id": "t",
        "project_id": "p",
        "owner_id": "o",
        "brief": "b",
        "status": "ready",
        "fingerprint": fingerprint,
    }


def test_task_brief_stamped_under_v1_is_not_stale(stamped, monkeypatch):
    from services import assistant_tasks

    active(monkeypatch, stamped)
    assert assistant_tasks._stale(_task()) is False
    edit(stamped)
    assert assistant_tasks._stale(_task()) is True


# ── services/run_envelope.py ──────────────────────────────────────────────────


def _envelope(chain=()):
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    return {
        "id": "e",
        "state": "granted",
        "task_id": "t",
        "project_id": "p",
        "owner_id": "o",
        "expires_at": expires,
        "budget": {"solves": 1},
        "fingerprint": V1[0],
        "chain": list(chain),
        "suspended": None,
    }


@pytest.fixture
def envelope_ctx(stamped, monkeypatch):
    from harness import runner
    from services import run_envelope

    stamped.project_uuid = "p"
    monkeypatch.setattr(runner, "budget_spent", lambda task: False)
    monkeypatch.setattr(run_envelope, "_handover_unbound", lambda envelope, task: False)
    return stamped


def test_envelope_standing_on_a_v1_chain_holds(envelope_ctx):
    from services import run_envelope

    session = types.SimpleNamespace(owner_user_id="o")
    for envelope in (
        _envelope(),
        _envelope([{"after_change": "c", "fingerprint": V1[0]}]),
    ):
        assert run_envelope._standing(session, envelope, _task(), envelope_ctx) is None
    edit(envelope_ctx)
    assert (
        run_envelope._standing(session, _envelope(), _task(), envelope_ctx) == "drift"
    )


def test_chain_head_on_a_v1_link_is_no_drift(envelope_ctx, monkeypatch):
    from services import run_envelope

    envelope = _envelope(
        [{"after_change": "c", "fingerprint": V1[0], "network_revision": 0}]
    )
    monkeypatch.setattr(run_envelope, "live", lambda path: True)
    monkeypatch.setattr(run_envelope, "_load", lambda path: envelope)
    read = {}
    assert run_envelope.chain_head("task.json", envelope_ctx, read=read) == (
        V1[0],
        None,
    )
    assert read["envelope_id"] == "e" and read["fingerprint"] == V1[0]
    assert read["exact"] == W._network_input_fingerprint(envelope_ctx, exact=True)
    edit(envelope_ctx)
    assert run_envelope.chain_head("task.json", envelope_ctx)[1] == "drift"


def test_pickup_of_an_identity_read_under_v1_is_admitted(
    envelope_ctx, monkeypatch, tmp_path
):
    """`identity(recorded=)`: a write's expected identity read before the recipe moved (its plain and exact v1
    digests) is picked up; an edit is drift."""
    from services import run_envelope

    monkeypatch.setattr(run_envelope, "_load", lambda path: _envelope())
    monkeypatch.setattr(run_envelope, "_standing", lambda *a, **k: None)
    task = tmp_path / "task.json"
    task.write_text(json.dumps(_task()))
    expected = {
        "envelope_id": "e",
        "fingerprint": V1[0],
        "exact": V1[1],
        "network_revision": 0,
    }

    def pickup():
        return run_envelope._pickup(
            None, task, envelope_ctx, "get_network_summary", expected, lambda: True
        )

    assert pickup() is None
    envelope_ctx.network.generators.loc["gt", "marginal_cost"] = (
        56.0  # an edit the counter does not see
    )
    assert pickup() == "drift"


# ── services/experiments.py ───────────────────────────────────────────────────


def _v1(ctx):
    """The context's digests under the real (v1) recipes, before `newer_recipe` moves the newest."""
    return W._network_input_fingerprint(ctx), W._network_input_fingerprint(
        ctx, exact=True
    )


def _plans():
    from services import experiments as ex
    from tests.test_experiment_prerequisites import cases

    return [
        ex.start_experiment(title="Plain", cases=cases(), request_id="plain"),
        ex.start_experiment(
            title="Based", cases=cases(), request_id="based", baseline_run_id="base"
        ),
    ]


def _v1_baseline_run(ctx, project, root):
    from services import run_evidence

    plain = W._network_input_fingerprint(
        ctx
    )  # the real (v1) recipe, before `newer_recipe`
    run_evidence.publish_run(
        root,
        project,
        run_id="base",
        kind="simulation",
        status="completed",
        fingerprint=plain,
        sections={"summary": {"objective": 100}},
    )
    return plain


def test_experiment_preflight_prepared_under_v1_stays_validated(baseline, monkeypatch):
    """`_public_preflight`: a preflight (and its baseline run) stored under v1 reads validated; an edit stale."""
    from services import experiments as ex

    ctx, project, root = baseline
    plain = _v1_baseline_run(ctx, project, root)
    plans = _plans()
    for plan in plans:
        assert (
            ex.prepare_experiment(plan["experiment_id"])["preflight"]["status"]
            == "validated"
        )
    newer_recipe(monkeypatch)
    assert W._network_input_fingerprint(ctx) != plain
    for plan in plans:
        assert (
            ex.get_experiment(plan["experiment_id"])["preflight"]["status"]
            == "validated"
        )
    ctx.network.generators.at["G1", "p_nom"] = 19
    for plan in plans:
        assert (
            ex.get_experiment(plan["experiment_id"])["preflight"]["status"] == "stale"
        )


def test_experiment_prepares_on_a_baseline_run_recorded_under_v1(baseline, monkeypatch):
    """`prepare_experiment`'s baseline evidence: a run recorded under v1 is the current inputs' run, and the
    preflight keeps its recorded fingerprint; an edit refuses it."""
    from fastapi import HTTPException

    from services import experiments as ex
    from tests.test_experiment_prerequisites import cases

    ctx, project, root = baseline
    plain = _v1_baseline_run(ctx, project, root)
    newer_recipe(monkeypatch)
    based = _plans()[1]
    prepared = ex.prepare_experiment(based["experiment_id"])
    assert prepared["preflight"]["baseline"]["input_fingerprint"] == plain
    assert prepared["preflight"]["status"] == "validated"
    # Read back: the baseline run's v1 fingerprint is compared with the current inputs, not the preflight's.
    assert (
        ex.get_experiment(based["experiment_id"])["preflight"]["status"] == "validated"
    )
    other = ex.start_experiment(
        title="Again", cases=cases(), request_id="again", baseline_run_id="base"
    )
    ctx.network.generators.at["G1", "p_nom"] = 19
    with pytest.raises(HTTPException) as refused:
        ex.prepare_experiment(other["experiment_id"])
    assert refused.value.detail["error_kind"] == "experiment_baseline_unavailable"


# ── services/study_chain (probe, evaluate, bundle_chain) ──────────────────────


def _pin_all(project_dir, fingerprint):
    from services import study_chain
    from services.study_chain import record as R

    keys = {"inputs": [IT], "load": [PUE]}
    for stage in R.STAGES:
        kw = {"network_fingerprint": fingerprint} if stage in R.READS_NETWORK else {}
        study_chain.record_stage(
            project_dir, stage, ledger_keys=keys.get(stage, ()), **kw
        )


def _network_stale(state):
    return {
        r["stage"]
        for r in state["stages"]
        if "network" in (r.get("stale_because") or [])
    }


def _walks(monkeypatch):
    """Count the input walks (`W._input_digests`)."""
    count = [0]
    real = W._input_digests

    def counted(*a, **k):
        count[0] += 1
        return real(*a, **k)

    monkeypatch.setattr(W, "_input_digests", counted)
    return count


@pytest.fixture
def resident(stamped, monkeypatch):
    from services import study_chain

    monkeypatch.setattr(study_chain, "_resident", lambda name, key: stamped)
    monkeypatch.setattr(study_chain, "_quiet", lambda ctx: 1)
    return stamped


def test_study_chain_probe_finds_v1_pins_current_from_one_walk(
    resident, proj, monkeypatch
):
    """`NetworkProbe.matching` / `evaluate(network_match=)`: stages pinned under v1 read done on the live
    network, and the poll walks the inputs once whatever the number of pinned stages (GK B R2)."""
    from services import study_chain

    _pin_all(proj, V1[0])
    walks = _walks(monkeypatch)
    probe = study_chain.network_probe("p", "k")
    state = study_chain.chain_state(proj, probe)
    assert walks[0] == 1
    assert probe.fingerprint != V1[0] and probe.matching(V1[0]) == V1[0]
    assert _network_stale(state) == set() and {
        r["status"] for r in state["stages"]
    } == {"done"}
    edit(resident)
    runs._clear_cache_for_tests()
    probe = study_chain.network_probe("p", "k")
    assert probe.matching(V1[0]) == probe.fingerprint != V1[0]
    assert _network_stale(study_chain.chain_state(proj, probe))


def test_bundle_chain_saved_fork_pinned_under_v1_is_current_from_one_walk(
    stamped, proj, monkeypatch
):
    """bundle_chain's saved-fork probe: one walk, and a v1 pin matches from its digest set (GK B R2)."""
    from services import ic_sensitivity
    from services.study_chain import bundle_chain

    _pin_all(proj, V1[0])
    monkeypatch.setattr(ic_sensitivity, "_load_saved", lambda d, name: stamped)
    walks = _walks(monkeypatch)
    state = bundle_chain.comparison_state(proj, "fork")
    assert walks[0] == 1 and _network_stale(state) == set()
    edit(stamped)
    assert _network_stale(bundle_chain.comparison_state(proj, "fork"))


# ── services/study/supply_architecture_runner.py ──────────────────────────────


def test_supply_architectures_on_a_v1_saved_base_are_not_stale(monkeypatch):
    from services.study import supply_architecture_runner as sar

    saved_base = fixture_ctx()
    newer_recipe(monkeypatch)
    monkeypatch.setattr(W, "_load_context", lambda row: saved_base)
    row = types.SimpleNamespace(id=uuid.uuid4())
    saved = {"base_project_id": str(row.id), "base_fingerprint": V1[0]}
    assert sar._stale(saved, row) is False
    edit(types.SimpleNamespace(network=saved_base.network, network_revision=0))
    assert sar._stale(saved, row) is True


# ── services/run_envelope.py: the grant ───────────────────────────────────────


def test_a_brief_approved_under_v1_can_be_granted(session, site, profile, monkeypatch):
    """`decide`'s grant: a brief stored before the recipe moved is not stale, and the envelope's first link
    echoes the brief's recorded fingerprint rather than a recomputed one."""
    from services import run_envelope

    task = start()
    recorded = json.loads(task_path(site[1], task).read_text())["fingerprint"]
    newer_recipe(monkeypatch)
    assert runs.active_input_fingerprint() != recorded
    run_envelope.decide(session, task["task_id"], "unattended")
    granted = json.loads(run_envelope.path_for(task_path(site[1], task)).read_text())
    assert granted["state"] == "granted" and granted["fingerprint"] == recorded


def test_a_brief_approved_under_v1_can_be_granted_with_a_new_project(
    host, session, site, monkeypatch
):
    """`_grant_setup`'s precheck (the create-at-grant path, under the hand-over lock): a host brief stored
    before the recipe moved is not stale, so the run's project is created and the run handed over."""
    from services import run_envelope

    view = _intake_start(host, f"Intake {uuid.uuid4().hex[:6]}")
    recorded = json.loads(task_path(site[1], view).read_text())["fingerprint"]
    newer_recipe(monkeypatch)
    assert runs.active_input_fingerprint() != recorded
    message = run_envelope.decide(
        session,
        view["task_id"],
        "unattended",
        intake_digest=view["run"]["intake"]["digest"],
    )
    assert "was created" in message


# ── services/workflow_tools.py: run_sensitivity_sweep ─────────────────────────


def test_sweep_reuses_a_case_stored_under_v1(baseline, monkeypatch):
    """The name-conflict check: a case whose spec was stored under v1 (its base and input fingerprints) is the
    same case after the recipe moved, not a conflict; another value still conflicts."""
    from fastapi import HTTPException

    from services import chat_tools
    from tests.test_workflow_tools import case

    _ctx, project_id, _path = baseline
    monkeypatch.setattr(
        chat_tools, "solve_queue_enqueue", lambda project_id: {"id": "job"}
    )
    first = chat_tools.run_sensitivity_sweep(project_id, [case()])
    assert first["status"] == "submitted" and first["cases"][0]["created"], first
    newer_recipe(monkeypatch)
    again = chat_tools.run_sensitivity_sweep(project_id, [case()])
    assert again["status"] == "submitted" and not again["cases"][0]["created"], again
    with pytest.raises(HTTPException) as refused:
        chat_tools.run_sensitivity_sweep(project_id, [case(value=30)])
    assert refused.value.detail["error_kind"] == "sensitivity_name_conflict"


# ── services/run_envelope.py: settle, the covered write's receipt, the answer path ──


def _locked(ctx):
    import threading

    ctx.mutation_lock, ctx.solver_state_lock = threading.Lock(), threading.Lock()
    return ctx


@pytest.fixture
def v1_chain(envelope_ctx, monkeypatch, tmp_path):
    """A live envelope whose chain head is a v1 link, and its task (v1 brief) on disk; saves are kept."""
    from services import run_envelope

    envelope = _envelope(
        [
            {
                "after_change": "c",
                "fingerprint": V1[0],
                "exact": V1[1],
                "network_revision": 0,
            }
        ]
    )
    monkeypatch.setattr(run_envelope, "_load", lambda path: envelope)
    monkeypatch.setattr(run_envelope, "_save", lambda path, saved: None)
    task = tmp_path / "task.json"
    task.write_text(json.dumps(_task()))
    return _locked(envelope_ctx), envelope, task


def test_settle_after_a_step_that_changed_nothing_keeps_the_v1_head(v1_chain):
    """`settle` without a receipt: unchanged inputs keep the v1 head (no newest-recipe link, the brief keeps
    its v1 stamp); an edit appends the newest digest."""
    from services import run_envelope

    ctx, envelope, task = v1_chain
    run_envelope.settle(task, "c2", ctx, V1[0])
    assert (
        len(envelope["chain"]) == 1
        and json.loads(task.read_text())["fingerprint"] == V1[0]
    )
    edit(ctx)
    run_envelope.settle(task, "c3", ctx, V1[0])
    assert (
        envelope["chain"][-1]["fingerprint"]
        == W._network_input_fingerprint(ctx)
        != V1[0]
    )


def test_a_covered_step_that_changed_nothing_settles_on_the_v1_head(
    v1_chain, monkeypatch
):
    """`admitted_write`'s receipt is matched against the identity the step started from, so its `settle_own`
    adds no newest-recipe link."""
    from services import run_envelope

    ctx, envelope, task = v1_chain
    monkeypatch.setattr(run_envelope, "_standing", lambda *a, **k: None)
    expected = {
        "envelope_id": "e",
        "fingerprint": V1[0],
        "exact": V1[1],
        "network_revision": 0,
    }
    receipts = []
    with run_envelope.admitted_write(
        None,
        task,
        ctx,
        call_id="c2",
        tool="get_network_summary",
        expected=expected,
        recheck=lambda: True,
        receipts=receipts,
    ):
        pass
    assert (receipts[0]["fingerprint"], receipts[0]["exact"]) == V1
    run_envelope.settle_own(task, "c2", ctx, V1[0], receipts)
    assert (
        len(envelope["chain"]) == 1
        and json.loads(task.read_text())["fingerprint"] == V1[0]
    )


def test_a_runner_step_from_a_v1_chain_head_adds_no_link(v1_chain, monkeypatch):
    """The runner's whole sequence: `chain_head` fills the step's `expected` identity, `admitted_write` takes
    its receipt and `settle_own` settles it. A step that changed nothing leaves the v1 head and the brief's
    v1 stamp as they were."""
    from services import run_envelope

    ctx, envelope, task = v1_chain
    monkeypatch.setattr(run_envelope, "live", lambda path: True)
    monkeypatch.setattr(run_envelope, "_standing", lambda *a, **k: None)
    expected = {}
    assert run_envelope.chain_head(task, ctx, read=expected) == (V1[0], None)
    receipts = []
    with run_envelope.admitted_write(
        None,
        task,
        ctx,
        call_id="c2",
        tool="get_network_summary",
        expected=expected,
        recheck=lambda: True,
        receipts=receipts,
    ):
        pass
    run_envelope.settle_own(task, "c2", ctx, V1[0], receipts)
    assert (
        len(envelope["chain"]) == 1
        and json.loads(task.read_text())["fingerprint"] == V1[0]
    )


def test_a_card_write_answers_from_a_v1_chain_head(v1_chain, monkeypatch):
    """`answering`: the write's `before` is matched against the v1 chain head (so `run_answers.answer` sees
    `head == before`), an unchanged write's `after` equals it, and a real edit's `after` is the newest digest."""
    from services import run_envelope

    ctx, _envelope_, task = v1_chain
    ctx.project_uuid = "p"
    active(monkeypatch, ctx)
    monkeypatch.setattr(run_envelope, "_waiting_on_data", lambda owner: (task, "t"))
    got = []
    monkeypatch.setattr(
        run_envelope, "settle_answer", lambda path, **kw: got.append(kw)
    )
    session = types.SimpleNamespace(owner_user_id="o", session_id="chat")
    with run_envelope.answering(session, "call", edit_card=True):
        pass
    assert got[-1]["before"] == got[-1]["after"]["fingerprint"] == V1[0]
    with run_envelope.answering(session, "call", edit_card=True):
        edit(ctx)
    assert (
        got[-1]["before"]
        == V1[0]
        != got[-1]["after"]["fingerprint"]
        == W._network_input_fingerprint(ctx)
    )


# ── services/ic_sensitivity.py: a step against the sweep's recorded base ──────


def test_ic_sensitivity_step_on_a_base_recorded_under_v1_is_not_stale(
    stamped, monkeypatch
):
    """`evaluate`: the base fingerprint recorded at sweep start (v1) matches the unchanged saved project, so the
    step gets past the stale checks (to the stop check here); an edit is stale."""
    import threading

    from services import ic_sensitivity as ics

    monkeypatch.setattr(ics, "_load_saved", lambda d, name: stamped)
    monkeypatch.setattr(
        ics,
        "_saved_key",
        lambda ctx, digest: ("h", {}, W._network_input_fingerprint(ctx)),
    )
    stop = threading.Event()
    stop.set()
    base = {"fingerprint": V1[0], "assumptions_hash": "h"}
    with pytest.raises(ics.StepAborted):
        ics.evaluate("/x", "P", base, "capex:low", stop)
    edit(stamped)
    with pytest.raises(ics.StepStale, match="saved project changed"):
        ics.evaluate("/x", "P", base, "capex:low", stop)


# ── FP-OLD-1 slice B mutation pins ────────────────────────────────────────────


def test_chain_head_with_an_unreadable_first_read_takes_no_second_walk(
    envelope_ctx, monkeypatch
):
    """`chain_head`: a first identity read with no fingerprint is `fingerprint_unreadable` at once; the
    recorded-link walk runs only on a readable mismatch, even when it would succeed."""
    from services import run_envelope

    envelope = _envelope(
        [{"after_change": "c", "fingerprint": V1[0], "network_revision": 0}]
    )
    monkeypatch.setattr(run_envelope, "live", lambda path: True)
    monkeypatch.setattr(run_envelope, "_load", lambda path: envelope)
    monkeypatch.setattr(
        run_envelope,
        "identity",
        lambda ctx, exact=True, recorded=None: {
            "fingerprint": None,
            "exact": None,
            "network_revision": 0,
        },
    )
    walks = []
    monkeypatch.setattr(
        run_envelope,
        "_fingerprint",
        lambda ctx, recorded=None: walks.append(recorded) or V1[0],
    )
    current, reason = run_envelope.chain_head("task.json", envelope_ctx)
    assert not current and reason == "fingerprint_unreadable"
    assert walks == []


def test_experiment_preflight_stale_through_its_exact_digest_alone(
    baseline, monkeypatch
):
    """`_public_preflight`: a sub-precision edit keeps the plain digest and moves the exact one; it reads stale."""
    from services import experiments as ex

    ctx, _project, _root = baseline
    plan = _plans()[0]
    assert (
        ex.prepare_experiment(plan["experiment_id"])["preflight"]["status"]
        == "validated"
    )
    newer_recipe(monkeypatch)
    plain, exact = (
        W._network_input_fingerprint(ctx),
        W._network_input_fingerprint(ctx, exact=True),
    )
    ctx.network.generators.at["G1", "marginal_cost"] = 10 + 1e-12
    assert W._network_input_fingerprint(ctx) == plain
    assert W._network_input_fingerprint(ctx, exact=True) != exact
    assert ex.get_experiment(plan["experiment_id"])["preflight"]["status"] == "stale"


class _Reparented:
    """A project row read through, with another parent."""

    def __init__(self, row):
        self._row = row

    def __getattr__(self, name):
        return uuid.uuid4() if name == "parent_project_id" else getattr(self._row, name)


@pytest.mark.parametrize("mismatch", ["parent", "spec", "inputs"])
def test_sweep_name_conflict_on_each_mismatch_of_a_v1_case(
    baseline, monkeypatch, mismatch
):
    """The name-conflict check: a case stored under v1 with matching inputs is accepted; another parent, a
    spec that differs, or saved inputs that no longer match are each a `sensitivity_name_conflict`."""
    from fastapi import HTTPException

    from services import chat_tools, project_registry
    from tests.test_workflow_tools import case

    _ctx, project_id, _path = baseline
    monkeypatch.setattr(
        chat_tools, "solve_queue_enqueue", lambda project_id: {"id": "job"}
    )
    first = chat_tools.run_sensitivity_sweep(project_id, [case()])
    assert first["status"] == "submitted" and first["cases"][0]["created"], first
    child_id = first["cases"][0]["project_id"]
    newer_recipe(monkeypatch)
    again = chat_tools.run_sensitivity_sweep(project_id, [case()])
    assert again["status"] == "submitted" and not again["cases"][0]["created"], again
    if mismatch == "parent":
        resolve = project_registry.resolve_project
        monkeypatch.setattr(
            project_registry,
            "resolve_project",
            lambda db, user, ref: (
                _Reparented(resolve(db, user, ref))
                if str(ref) == child_id
                else resolve(db, user, ref)
            ),
        )
    elif mismatch == "spec":
        with chat_tools._acting() as (db, user):
            spec_file = (
                project_registry.project_dir(
                    project_registry.resolve_project(db, user, child_id)
                )
                / W.SENSITIVITY_CASE_FILE
            )
        spec = json.loads(spec_file.read_text())
        spec["case"]["description"] = "another case"
        spec_file.write_text(json.dumps(spec))
    else:
        load = W._load_context

        def edited(project):
            loaded = load(project)
            if str(project.id) == child_id:
                loaded.network.generators.at["G1", "marginal_cost"] = 21
            return loaded

        monkeypatch.setattr(W, "_load_context", edited)
    with pytest.raises(HTTPException) as refused:
        chat_tools.run_sensitivity_sweep(project_id, [case()])
    assert refused.value.detail["error_kind"] == "sensitivity_name_conflict"


@pytest.mark.parametrize(
    "key", ["baseline_id", "baseline_fingerprint", "input_fingerprint", "case"]
)
def test_reconciliation_child_saved_refuses_each_spec_mismatch(
    stamped, monkeypatch, tmp_path, key
):
    """`_recover` at `child_saved`: the case's saved spec must match the plan's on each field."""
    from harness import experiment_execution as engine
    from harness import experiment_reconciliation as rec
    from services import experiments as ex
    from services import project_registry
    from tests.test_input_recipes_harness import PID, acting

    child = types.SimpleNamespace(id=PID, parent_project_id="base", name="case")
    acting(monkeypatch, child=child, saved=stamped)
    monkeypatch.setattr(engine, "_name", lambda record: "case")
    monkeypatch.setattr(engine, "_submission", lambda record: {"cases": [{"c": 1}]})
    monkeypatch.setattr(project_registry, "project_dir", lambda project: tmp_path)
    spec = {
        "baseline_id": "base",
        "baseline_fingerprint": "b",
        "input_fingerprint": "i",
        "case": {"c": 1},
    }
    monkeypatch.setattr(ex, "_read_json", lambda path: spec)
    record = {
        "project_id": "base",
        "preflight": {
            "exact_input_fingerprint": V1[1],
            "input_fingerprint": "b",
            "case_checks": [
                {"exact_input_fingerprint": V1[1], "input_fingerprint": "i"}
            ],
        },
    }
    ledger = {"case_project_id": None, "job_id": None}
    proof = {"phase": "child_saved", "finished": False, "case_project_id": PID}
    assert rec._recover(record, ledger, proof)[1] == "partial_effects"
    spec[key] = {"c": 2} if key == "case" else "other"
    assert rec._recover(record, ledger, proof) == (ledger, "unresolved")
