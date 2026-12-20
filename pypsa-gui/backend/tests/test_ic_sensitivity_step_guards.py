"""Live-voice 24 PR-A, Security review @7341eb0f: each guard around the chat
sensitivity step has a test that fails when the guard is removed: the card in
every mode (ALWAYS_CARD_TOOLS), the panel run checked at queue time, the
acting user on the job, a viewer refused through the loop, and the loop's own
approve-time re-check."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import types
import uuid

from services import ic_sensitivity as ics
from services.finance import sensitivity as S
from tests.test_ic_sensitivity_step import ARGS, BASE, _dispatch, _queue, env, refused  # noqa: F401


def test_the_card_shows_even_with_execution_auto_approve(env, monkeypatch):
    from harness import confirm

    monkeypatch.setattr(confirm, "AUTO_APPROVE_TIERS", frozenset({"execution"}))
    frames, result, _ = _dispatch(ARGS, decision="deny")
    assert [e for e, _ in frames if e == "tool_pending_confirmation"]
    assert result.get("is_error") and not env.q.jobs


def test_a_panel_run_started_between_card_and_queue_refuses(env, monkeypatch):
    bound = ics.card(ARGS)
    panel = types.SimpleNamespace(id=uuid.uuid4(), kind=ics.KIND, status="queued")
    monkeypatch.setattr(ics, "_enqueue", lambda *a, **kw: (panel, True))
    monkeypatch.setattr(env.q, "get_job", lambda jid: {"status": "queued"})
    ics.start(project_name="P", project_key="o:u", storage_dir=str(env.root), base=BASE)
    assert S.read_record(env.root)["status"] == "running"
    refused("ic_sensitivity_project_busy", _queue, ARGS, bound)
    assert not env.q.jobs and not (env.root / "run_evidence").exists()


def test_the_job_names_the_acting_user(env):
    from services import chat_tools

    chat_tools.set_acting_user("7b0c1c9e-0000-4000-8000-000000000009")
    try:
        _dispatch(ARGS)
    finally:
        chat_tools.set_acting_user(None)
    (job,) = env.q.jobs
    assert job.enqueued_by_user_id == "7b0c1c9e-0000-4000-8000-000000000009"


def _viewer(monkeypatch):
    from harness import restrictions

    snap = {"project_role": "view", "mode": "standard"}
    monkeypatch.setattr(restrictions, "capture", lambda session: snap)
    return snap


def test_a_viewer_is_refused_through_the_loop(env, monkeypatch):
    _viewer(monkeypatch)
    frames, result, content = _dispatch(ARGS)
    assert not [e for e, _ in frames if e == "tool_pending_confirmation"]
    assert result.get("is_error") and "project_view_only" in content
    assert not env.q.jobs


def test_a_viewer_is_not_offered_the_tool(env, monkeypatch):
    from harness import loop
    from services import chat_tools
    from services.chat_service import ChatSession

    _viewer(monkeypatch)
    session = ChatSession()
    chat_tools.set_chat_session(session)
    collector = []
    call = {
        "id": uuid.uuid4().hex,
        "name": "run_investment_sensitivity_step",
        "input": ARGS,
    }
    try:
        frames = list(
            loop.dispatch_tool_call(session, call, collector, offered_tool_names=set())
        )
    finally:
        chat_tools.set_chat_session(None)
    (err,) = [d for e, d in frames if e == "tool_error"]
    assert err["error_kind"] == "project_view_only" and not env.q.jobs


def test_the_loop_re_checks_the_card_before_the_handler(env, monkeypatch):
    """Pinned on its own: with the queue-time check made to pass, the
    approve-time `require_current` alone refuses a card gone stale."""
    seen = []
    real = ics.require_current

    def spy(args, bound):
        seen.append(dict(bound))
        return real(args, bound)

    monkeypatch.setattr(ics, "require_current", spy)

    def change():
        env.state["base"]["fingerprint"] = "changed"

    monkeypatch.setattr(ics, "queue_step", lambda args, **kw: {"status": "queued"})
    frames, result, content = _dispatch(ARGS, on_card=change)
    assert seen and seen[0]["fingerprint"] == "f0"
    assert result.get("is_error") and "sensitivity_step_card_stale" in content


def test_a_project_without_an_id_is_bound_by_its_name(env):
    env.ctx.project_uuid = None
    bound = ics.card(ARGS)
    assert bound["project"] == "P"
    env.ctx.loaded_project = "Q"
    refused("sensitivity_step_card_stale", ics.require_current, ARGS, bound)
