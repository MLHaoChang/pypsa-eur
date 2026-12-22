"""Live-voice 24 PR-B acceptance on the shipped IPP template (eh_ipp_hybrid): a
commercial experiment case prepared, advanced and submitted the way the chat
does it (next_call, the step's card, the engine's invoke) runs ONE sensitivity
step through the REAL run queue on a copy of the saved project. It completes on
run evidence that binds the prepared digests; its NPV equals the Results
panel's step for the same driver and side; the project's files stay
byte-identical but for the experiment's own records and the step's evidence,
and the live solve is untouched."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import threading

import pytest

from tests.test_ic_sensitivity_e2e import _live_state, _poll, _tree_digest, ipp  # noqa: F401

CHANGE = {"path": "commercial.sensitivity.capex", "value_type": "enum", "value": "high"}


@pytest.mark.live_solve
def test_a_commercial_case_runs_one_step_and_completes_on_its_evidence(
    ipp,
    session_ctx,
    seeded_identity,  # noqa: F811
):
    from harness import experiment_execution as engine
    from routers import results as R
    from services import chat_tools, experiments as ex, ic_sensitivity as ics
    from services.chat_service import ChatSession
    from services.pypsa_service import PyPSAService

    client, _report, root = ipp
    ctx = session_ctx(client)
    tree, live = _tree_digest(root), _live_state(client, ctx)
    cache = repr(R._state.get("investment_case_report"))
    chat_tools.set_acting_user(seeded_identity["user_id"])
    binding = PyPSAService._request_ctx.set(ctx)  # the chat request's project
    session = ChatSession()
    chat_tools.set_chat_session(session)
    try:
        _ctx, base = R._ics_base()
        eid = ex.start_experiment(
            title="Capex high",
            request_id="lv24-e2e",
            domain="commercial",
            cases=[{"id": "capex", "changes": [CHANGE]}],
        )["experiment_id"]
        preflight = ex.prepare_experiment(eid)["preflight"]
        assert preflight["input_fingerprint"] == base["fingerprint"]
        assert preflight["baseline"]["assumptions_hash"] == base["assumptions_hash"]
        call = engine.advance_experiment(eid)["next_call"]
        assert call == {
            "tool": "run_investment_sensitivity_step",
            "args": {"driver": "capex", "side": "high"},
        }
        bound = ics.card(call["args"])
        ics.require_current(call["args"], bound)
        with ics.card_scope(bound):
            got = engine.invoke(
                session,
                call["tool"],
                call["args"],
                chat_tools.DISPATCHERS[call["tool"]],
            )
        view = _poll(
            lambda: (
                lambda v: v if v["status"] not in ("submitted", "running") else None
            )(engine.refresh_experiment(eid)),
            600,
            0.5,
        )
    finally:
        chat_tools.set_chat_session(None)
        PyPSAService._request_ctx.reset(binding)
        chat_tools.set_acting_user(None)

    assert view["status"] == "completed", view
    assert view["run_id"] == got["run_id"] and view["metric_basis"] == "absolute"
    panel = ics.evaluate(
        str(root), ctx.loaded_project, base, "capex:high", threading.Event()
    )
    assert view["npv"] == panel["npv"]  # GK B (111) P6: equal, not approximately
    assert view["irr"] == panel["irr"]

    # C4: only the experiment's records and the step's run evidence are new.
    after = _tree_digest(root)
    changed = {k for k in set(tree) | set(after) if tree.get(k) != after.get(k)}
    allowed = (
        "experiments/",
        "experiment_execution/",
        f"run_evidence/{got['run_id']}/",
    )
    assert changed and all(k.startswith(allowed) for k in changed), changed
    assert _live_state(client, ctx) == live
    assert repr(R._state.get("investment_case_report")) == cache
