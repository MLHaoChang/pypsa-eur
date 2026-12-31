"""A Study project (planning -> dynamics) has no network, so a LOPF enqueue is refused.

The UI hides Run LOPF on a Study (project-io 08); the route and the chat tool
`solve_queue_enqueue` refuse it too (project-io 11), naming Run study.
"""

import pytest
from fastapi import HTTPException

from services import chat_tools
from services.solve_queue import solve_queue


@pytest.fixture(autouse=True)
def _no_dispatch(monkeypatch):
    monkeypatch.setattr(
        solve_queue,
        "enqueue_unique",
        lambda *a, **k: pytest.fail("a Study must never reach the queue"),
    )


def test_route_refuses_a_study(client):
    study = chat_tools.gridspine_create_study(
        "Queue Refused Study", {"hours": 24, "k": 1}
    )
    r = client.post("/api/simulation/queue", json={"project_id": study["id"]})
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error_kind"] == "study_not_solvable_by_queue"
    assert "Run study" in detail["message"]


def test_chat_tool_surfaces_the_refusal(client):
    study = chat_tools.gridspine_create_study(
        "Tool Refused Study", {"hours": 24, "k": 1}
    )
    with pytest.raises(HTTPException) as ei:
        chat_tools.solve_queue_enqueue(study["id"])
    assert ei.value.status_code == 409
    assert ei.value.detail["error_kind"] == "study_not_solvable_by_queue"


def test_dispatch_tool_call_carries_error_kind(client, seeded_identity, monkeypatch):
    """ERROR-KIND-KEY-1: through loop.dispatch_tool_call, the real route's refusal
    reaches the tool_error frame and the collector (enqueue_solve is not patched)."""
    import json
    import threading
    import time

    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services import chat_service, dirty_state

    chat_service._reset_sessions_for_tests()
    monkeypatch.setattr(dirty_state, "mark_dirty", lambda: None)
    monkeypatch.setattr(dirty_state, "bump_revision", lambda: None)
    study = chat_tools.gridspine_create_study(
        "Dispatch Refused Study", {"hours": 24, "k": 1}
    )

    session = ChatSession(model="m", owner_user_id=str(seeded_identity["user_id"]))
    frames, collector = [], []

    def run():
        chat_tools.set_acting_user(
            seeded_identity["user_id"]
        )  # the thread starts with no user
        for f in dispatch_tool_call(
            session,
            {
                "id": "tu_1",
                "name": "solve_queue_enqueue",
                "input": {"project_id": study["id"]},
            },
            collector,
            offered_tool_names={"solve_queue_enqueue"},
        ):
            frames.append(f)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    deadline = time.monotonic() + 10
    decided = False
    while t.is_alive() and time.monotonic() < deadline:
        card = next((p for e, p in frames if e == "tool_pending_confirmation"), None)
        if card is not None and not decided:
            session.record_decision(card["confirmation_token"], "approve")
            decided = True
        time.sleep(0.01)
    t.join(5)
    assert not t.is_alive(), frames
    kinds = [p.get("error_kind") for e, p in frames if e == "tool_error"]
    assert "study_not_solvable_by_queue" in kinds, frames
    assert "study_not_solvable_by_queue" in json.dumps(collector)
