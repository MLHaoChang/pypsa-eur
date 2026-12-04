"""The get_time_base_fidelity chat tool (DC chain 12): the route's payload without the view-only curves and traces."""

from __future__ import annotations

from services import time_base_fidelity as F
from services.chat_dispatchers.time_base_fidelity import (
    DISPATCHERS,
    get_time_base_fidelity,
)
from tests.test_chat_report_tools import PROJECT, project  # noqa: F401
from tests.test_time_base_fidelity import _hand_net


def _ctx():
    from services.pypsa_service import PyPSAService

    return PyPSAService.get_active_context()


def test_the_tool_is_registered_and_read_only():
    from harness.catalogue import TOOL_ROUTES, safety_tier_for

    assert "get_time_base_fidelity" in DISPATCHERS
    assert TOOL_ROUTES["get_time_base_fidelity"] == [
        ("GET", "/api/projects/{name}/time-base-fidelity")
    ]
    assert safety_tier_for("get_time_base_fidelity") == "read"


def test_the_result_is_the_routes_figures_without_curves_or_traces(project):  # noqa: F811
    ctx = _ctx()
    cfg = ctx.solver_state["solver_config"]
    original = ctx.network
    cfg.lf_time_base = "monthly_linked"
    ctx.network = _hand_net()
    try:
        out = get_time_base_fidelity()
    finally:
        ctx.network = original
        cfg.lf_time_base = "clustered"
    assert out["score"]["value"] == 63 and out["score"]["band"] == "poor"
    assert [m["id"] for m in out["metrics"]] == [
        "severity",
        "peak_net_load",
        "renewable_yield",
    ]
    assert [c["id"] for c in out["stress_cases"]] == ["best", "average", "worst"]
    assert F.NOT_EVALUATED_NOTE in out["notes"]
    assert "duration_curves" not in out and "member_traces" not in out


def test_a_project_without_linked_days_is_refused_in_plain_words(project):  # noqa: F811
    assert _kinds() == ["time_base_not_linked"]


def _kinds():
    """The tool_error kinds of one get_time_base_fidelity call through THE per-call path."""
    import uuid

    from harness.session import ChatSession
    from harness.loop import dispatch_tool_call

    tu = {"id": uuid.uuid4().hex, "name": "get_time_base_fidelity", "input": {}}
    frames = list(dispatch_tool_call(ChatSession(), tu, []))
    return [d["error_kind"] for e, d in frames if e == "tool_error"]


def test_not_open_and_unreadable_reach_chat_as_typed_errors(project, monkeypatch):  # noqa: F811
    from services import study_chain

    ctx = _ctx()
    cfg = ctx.solver_state["solver_config"]
    cfg.lf_time_base = "monthly_linked"
    try:
        assert _kinds() == [
            "time_base_unreadable"
        ]  # the demo network is not a whole year
        monkeypatch.setattr(study_chain, "_resident", lambda *a: None)
        assert _kinds() == ["time_base_not_open"]
    finally:
        cfg.lf_time_base = "clustered"
