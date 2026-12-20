"""Live-voice 24 PR-A acceptance on the shipped IPP template (eh_ipp_hybrid):
one sensitivity step queued the way the chat tool queues it (card, approve
re-check, queue under the card) runs through the REAL run queue on a copy of
the saved project. The project's files stay byte-identical but for the step's
own run evidence, the live solve is untouched (GK B (109) C4), the NPV equals
the Results panel's step for the same driver and side, and the evidence binds
the digests the card bound."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import json
import threading

import pytest

from tests.test_ic_sensitivity_e2e import _live_state, _poll, _tree_digest, ipp  # noqa: F401

ARGS = {"driver": "capex", "side": "high"}


@pytest.mark.live_solve
def test_one_chat_step_runs_on_a_copy_and_equals_the_panels_step(
    ipp,
    session_ctx,
    seeded_identity,  # noqa: F811
):
    from routers import results as R
    from services import chat_tools, ic_sensitivity as ics
    from services.pypsa_service import PyPSAService

    client, report, root = ipp
    ctx = session_ctx(client)
    tree, live = _tree_digest(root), _live_state(client, ctx)
    cache = repr(R._state.get("investment_case_report"))
    chat_tools.set_acting_user(seeded_identity["user_id"])
    binding = PyPSAService._request_ctx.set(ctx)  # the chat request's project
    try:
        _ctx, base = R._ics_base()
        bound = ics.card(ARGS)
        ics.require_current(ARGS, bound)
        with ics.card_scope(bound):
            got = ics.queue_step(ARGS, user_id=seeded_identity["user_id"])
    finally:
        PyPSAService._request_ctx.reset(binding)
        chat_tools.set_acting_user(None)
    assert bound["fingerprint"] == base["fingerprint"]

    run_id = got["run_id"]
    manifest = root / "run_evidence" / run_id / "manifest.json"
    _poll(lambda: manifest.exists() or None, 600, 0.5)
    run = json.loads(manifest.read_text())
    assert run["status"] == "completed", run.get("error")
    step = json.loads(
        (root / "run_evidence" / run_id / "sections" / "step.json").read_text()
    )
    assert step["base_assumptions_hash"] == bound["assumptions_hash"]
    assert step["input_fingerprint"] == bound["fingerprint"]
    assert (
        step["step_assumptions_hash"]
        and step["step_assumptions_hash"] != step["base_assumptions_hash"]
    )
    assert step["basis"] == "absolute" and step["base_case"] is False
    assert run["metrics"]["npv"]["value"] != report["npv_at_wacc"]

    # The panel's own step function on the same base gives the same NPV.
    panel = ics.evaluate(
        str(root), ctx.loaded_project, base, "capex:high", threading.Event()
    )
    assert run["metrics"]["npv"]["value"] == pytest.approx(panel["npv"], rel=1e-9)
    assert run["metrics"]["irr"]["value"] == pytest.approx(panel["irr"], rel=1e-9)

    # C4: only the step's run evidence is new; the live solve and the case cache are untouched.
    after = _tree_digest(root)
    changed = {k for k in set(tree) | set(after) if tree.get(k) != after.get(k)}
    assert changed and all(k.startswith(f"run_evidence/{run_id}/") for k in changed), (
        changed
    )
    assert _live_state(client, ctx) == live
    assert repr(R._state.get("investment_case_report")) == cache
