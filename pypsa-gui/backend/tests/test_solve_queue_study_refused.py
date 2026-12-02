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
