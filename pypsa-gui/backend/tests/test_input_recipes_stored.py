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
from datetime import datetime, timedelta, timezone

import pytest

from services import workflow_tools as W
from services.provenance_graph import runs
from tests.test_input_recipes import fixture_ctx, newer_recipe
from tests.test_input_recipes_sites import V1, active, edit, stamped  # noqa: F401
from tests.test_study_chain_store import IT, PUE, proj  # noqa: F401


@pytest.fixture(autouse=True)
def _fresh_cache():
    runs._clear_cache_for_tests()
    yield
    runs._clear_cache_for_tests()


# ── services/project_summary.py ───────────────────────────────────────────────


def test_project_summary_latest_run_of_a_v1_solve_is_current(stamped, monkeypatch, tmp_path):
    from services import project_summary, run_evidence

    record = {"run_id": "r1", "status": "completed", "fingerprint": V1[0]}
    monkeypatch.setattr(run_evidence, "_all_records", lambda root, project_id: [record])

    def latest():
        return project_summary.summarise(
            stamped.network, solver_config=None, project_id="p", project_name="p", root=tmp_path,
            live_ctx=stamped,
        )["latest_run"]["current"]

    assert latest() is True
    edit(stamped)
    assert latest() is False


# ── services/assistant_tasks.py ───────────────────────────────────────────────


def _task(fingerprint=V1[0]):
    return {"task_id": "t", "id": "t", "project_id": "p", "owner_id": "o", "brief": "b",
            "status": "ready", "fingerprint": fingerprint}


def test_task_brief_stamped_under_v1_is_not_stale(stamped, monkeypatch):
    from services import assistant_tasks

    active(monkeypatch, stamped)
    assert assistant_tasks._stale(_task()) is False
    edit(stamped)
    assert assistant_tasks._stale(_task()) is True


# ── services/run_envelope.py ──────────────────────────────────────────────────


def _envelope(chain=()):
    expires = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    return {"id": "e", "state": "granted", "task_id": "t", "project_id": "p", "owner_id": "o",
            "expires_at": expires, "budget": {"solves": 1}, "fingerprint": V1[0], "chain": list(chain),
            "suspended": None}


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
    for envelope in (_envelope(), _envelope([{"after_change": "c", "fingerprint": V1[0]}])):
        assert run_envelope._standing(session, envelope, _task(), envelope_ctx) is None
    edit(envelope_ctx)
    assert run_envelope._standing(session, _envelope(), _task(), envelope_ctx) == "drift"


def test_chain_head_on_a_v1_link_is_no_drift(envelope_ctx, monkeypatch):
    from services import run_envelope

    envelope = _envelope([{"after_change": "c", "fingerprint": V1[0], "network_revision": 0}])
    monkeypatch.setattr(run_envelope, "live", lambda path: True)
    monkeypatch.setattr(run_envelope, "_load", lambda path: envelope)
    read = {}
    assert run_envelope.chain_head("task.json", envelope_ctx, read=read) == (V1[0], None)
    assert read["envelope_id"] == "e" and read["exact"] == W._network_input_fingerprint(envelope_ctx, exact=True)
    edit(envelope_ctx)
    assert run_envelope.chain_head("task.json", envelope_ctx)[1] == "drift"


def test_pickup_of_an_identity_read_under_v1_is_admitted(envelope_ctx, monkeypatch, tmp_path):
    """`identity(recorded=)`: a write's expected identity read before the recipe moved (its plain and exact v1
    digests) is picked up; an edit is drift."""
    from services import run_envelope

    monkeypatch.setattr(run_envelope, "_load", lambda path: _envelope())
    monkeypatch.setattr(run_envelope, "_standing", lambda *a, **k: None)
    task = tmp_path / "task.json"
    task.write_text(json.dumps(_task()))
    expected = {"envelope_id": "e", "fingerprint": V1[0], "exact": V1[1], "network_revision": 0}

    def pickup():
        return run_envelope._pickup(None, task, envelope_ctx, "get_network_summary", expected, lambda: True)

    assert pickup() is None
    envelope_ctx.network.generators.loc["gt", "marginal_cost"] = 56.0  # an edit the counter does not see
    assert pickup() == "drift"


# ── services/experiments.py ───────────────────────────────────────────────────


from tests.test_workflow_tools import baseline  # noqa: E402, F401


def _v1(ctx):
    """The context's digests under the real (v1) recipes, before `newer_recipe` moves the newest."""
    return W._network_input_fingerprint(ctx), W._network_input_fingerprint(ctx, exact=True)


def _plans():
    from services import experiments as ex
    from tests.test_experiment_prerequisites import cases

    return [ex.start_experiment(title="Plain", cases=cases(), request_id="plain"),
            ex.start_experiment(title="Based", cases=cases(), request_id="based", baseline_run_id="base")]


def _v1_baseline_run(ctx, project, root):
    from services import run_evidence

    plain = W._network_input_fingerprint(ctx)  # the real (v1) recipe, before `newer_recipe`
    run_evidence.publish_run(root, project, run_id="base", kind="simulation", status="completed",
                             fingerprint=plain, sections={"summary": {"objective": 100}})
    return plain


def test_experiment_preflight_prepared_under_v1_stays_validated(baseline, monkeypatch):
    """`_public_preflight`: a preflight (and its baseline run) stored under v1 reads validated; an edit stale."""
    from services import experiments as ex

    ctx, project, root = baseline
    plain = _v1_baseline_run(ctx, project, root)
    plans = _plans()
    for plan in plans:
        assert ex.prepare_experiment(plan["experiment_id"])["preflight"]["status"] == "validated"
    newer_recipe(monkeypatch)
    assert W._network_input_fingerprint(ctx) != plain
    for plan in plans:
        assert ex.get_experiment(plan["experiment_id"])["preflight"]["status"] == "validated"
    ctx.network.generators.at["G1", "p_nom"] = 19
    for plan in plans:
        assert ex.get_experiment(plan["experiment_id"])["preflight"]["status"] == "stale"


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
    other = ex.start_experiment(title="Again", cases=cases(), request_id="again", baseline_run_id="base")
    ctx.network.generators.at["G1", "p_nom"] = 19
    with pytest.raises(HTTPException) as refused:
        ex.prepare_experiment(other["experiment_id"])
    assert refused.value.detail["error_kind"] == "experiment_baseline_unavailable"
