"""AA 33 PR 2: Energy flow and Load shape bind their own period, window and week.

Each tab keeps these in its own state. A chat navigation names them (the tool
checks each against what the tab offers), the browser opens on them, and the
ACK binds that view. A summary read at the same view then says "showing".
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import pytest
from fastapi import HTTPException

from harness import displayed_adapters, navigation
from services import chat_tools
from tests.test_aa06_displayed_s3a import _ack_body, _turn
from tests.test_aa06_displayed_s3a import solved  # noqa: F401
from tests.test_aa06_displayed_s3b2 import periods  # noqa: F401
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401
from tests.test_assistant_capabilities import session  # noqa: F401

TABS = [("flows", "get_energy_flows"), ("loadshape", "get_load_shape")]


def _navigate(turn, tab, **params):
    return navigation.issue(
        turn, {"kind": "navigate", "panel_id": "results", "results_tab": tab, **params}
    )


def _shown(client, tab, **params):
    """The binding the browser renders for these query params."""
    if tab == "loadshape":
        params.setdefault("week", 0)  # LoadShapeTab always sends its week
    response = client.get(f"/api/results/displayed/{tab}", params=params)
    assert response.status_code == 200, response.text
    return response.json()["binding"]


def _ack_ok(client, ack):
    response = client.post("/api/chat/ui-ack", json=_ack_body(ack))
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("tab,tool", TABS)
def test_a_period_and_window_bind_and_a_read_of_them_says_showing(
    client, periods, tab, tool
):
    """The acceptance: a non-default period and window, a read at that view."""
    turn = _turn(periods)
    read = chat_tools.DISPATCHERS[tool](period=2040, window_from=1, window_to=1)
    assert read["status"] == "ok", read
    turn.note_read(tool, read)
    ack = _navigate(turn, tab, results_period=2040, window_from=1, window_to=1)
    binding = ack["source_binding"]
    assert (binding["period"], binding["window_from"], binding["window_to"]) == (
        2040,
        1,
        1,
    )
    assert binding == _shown(client, tab, period=2040, **{"from": 1, "to": 1})
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "showing"
    assert out["read_scope"] == displayed_adapters.SUMMARY_SCOPE


@pytest.mark.parametrize("tab,tool", TABS)
def test_a_read_of_the_default_period_is_opened_at_another(client, periods, tab, tool):
    turn = _turn(periods)
    turn.note_read(tool, chat_tools.DISPATCHERS[tool]())
    ack = _navigate(turn, tab, results_period=2040)
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


@pytest.mark.parametrize("tab,_tool", TABS)
def test_the_tool_drops_a_whole_period_window(periods, tab, _tool):
    """The tab's slider sends no bounds for the whole period, so neither may the
    navigation: a whole-period window and no window bind alike."""
    event = chat_tools.ui_open_panel(
        "results", results_tab=tab, results_period=2040, window_from=0, window_to=1
    )
    assert "window_from" not in event and event["results_period"] == 2040


@pytest.mark.parametrize("tab,_tool", TABS)
def test_no_window_binds_as_the_browser_fetches_the_whole_period(
    client, periods, tab, _tool
):
    ack = _navigate(_turn(periods), tab, results_period=2040)
    assert ack["source_binding"] == _shown(client, tab, period=2040)
    assert ack["source_binding"]["window_from"] is None
    _ack_ok(client, ack)


def test_load_shape_binds_week_0_as_the_tab_opens_on_it(client, solved):
    """LoadShapeTab sends week 0 from the start, so a navigation with no week
    binds week 0, never null (which the browser never renders)."""
    ack = _navigate(_turn(solved), "loadshape")
    assert ack["source_binding"]["week"] == 0
    assert ack["source_binding"] == _shown(client, "loadshape")
    _ack_ok(client, ack)


def test_a_named_week_binds_and_a_read_of_it_says_showing(client, solved):
    turn = _turn(solved)
    turn.note_read(
        "get_load_shape", chat_tools.DISPATCHERS["get_load_shape"](view="week", week=0)
    )
    ack = _navigate(turn, "loadshape", results_week=0)
    assert ack["source_binding"] == _shown(client, "loadshape", week=0)
    _ack_ok(client, ack)
    assert navigation.display(turn, ack, wait=0)["say"] == "showing"


def test_the_events_carry_the_view_to_the_browser(periods):
    event = chat_tools.ui_open_panel(
        "results",
        results_tab="loadshape",
        results_period=2030,
        window_from=1,
        window_to=1,
    )
    assert {k: event[k] for k in ("results_period", "window_from", "window_to")} == {
        "results_period": 2030,
        "window_from": 1,
        "window_to": 1,
    }


@pytest.mark.parametrize(
    "fixture,kwargs,field,message",
    [
        (
            "periods",
            {"results_tab": "flows", "results_period": 2050},
            "results_period",
            "Energy flow offers periods 2030, 2040; pick one of them.",
        ),
        (
            "solved",
            {"results_tab": "loadshape", "results_period": 2030},
            "results_period",
            "Load shape shows one modelled year here; open it without a period.",
        ),
        (
            "periods",
            {
                "results_tab": "flows",
                "results_period": 2040,
                "window_from": 0,
                "window_to": 2,
            },
            "window_from",
            "Energy flow shows 2 snapshots in period 2040; use positions 0 to 1.",
        ),
        (
            "solved",
            {"results_tab": "loadshape", "results_week": 1},
            "results_week",
            "Load shape offers weeks 2026-W02 to 2026-W02 in the modelled year "
            "(week 0 to 0); pick one of them.",
        ),
        (
            "periods",
            {"results_tab": "loadshape", "results_week": 0},
            "results_week",
            "Load shape has no calendar weeks here; open it without a week.",
        ),
        (
            "solved",
            {"results_tab": "flows", "results_week": 0},
            "results_week",
            "A period opens only Energy flow or Load shape, and a week only Load shape.",
        ),
        (
            "solved",
            {"results_tab": "dispatch", "results_period": 2030},
            "results_period",
            "A period opens only Energy flow or Load shape, and a week only Load shape.",
        ),
    ],
)
def test_a_view_the_tab_does_not_offer_is_refused_in_its_words(
    request, fixture, kwargs, field, message
):
    request.getfixturevalue(fixture)
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel("results", **kwargs)
    assert refused.value.detail == {
        "error_kind": "invalid_navigation",
        "field": field,
        "message": message,
    }


@pytest.mark.parametrize(
    "tab,params",
    [
        ("flows", {"results_week": 0}),
        ("dispatch", {"results_period": 2030}),
        ("emissions", {"results_period": 2030}),
    ],
)
def test_issue_binds_no_view_a_tab_does_not_take(solved, tab, params):
    assert _navigate(_turn(solved), tab, **params) is None


# ── GK B (80) conditions on the PR 2 plan ──────────────────────────────────────


def _dispatch(session, args):
    """One ui_open_panel call through THE per-call path, `loop.dispatch_tool_call`."""
    import uuid

    from harness.loop import dispatch_tool_call

    tu = {"id": uuid.uuid4().hex, "name": "ui_open_panel", "input": args}
    collector: list = []
    frames = list(dispatch_tool_call(session, tu, collector))
    return frames + [("tool_result", c) for c in collector]


def _refused(frames):
    assert not [d for e, d in frames if e == "ui_event"], (
        frames
    )  # the screen never moves
    return [d["error_kind"] for e, d in frames if e == "tool_error"]


WINDOW_REFUSALS = [
    # from > to
    ({"window_from": 1, "window_to": 0}, "Use 0 <= window_from <= window_to."),
    # out of range inside period 2040 (2 snapshots), and past the whole horizon
    (
        {"window_from": 0, "window_to": 2},
        "Energy flow shows 2 snapshots in period 2040",
    ),
    ({"window_from": 0, "window_to": 9}, "Use 0 <= window_from <= window_to < 4."),
    ({"window_from": -1, "window_to": 1}, "Use 0 <= window_from <= window_to."),
    # non-integer: bool and float
    ({"window_from": True, "window_to": 1}, None),
    ({"window_from": 0, "window_to": 1.0}, None),
    ({"window_from": 0.5, "window_to": 1}, None),
    # one bound only
    ({"window_from": 0}, "Give window_from and window_to together, or neither."),
    ({"window_to": 1}, "Give window_from and window_to together, or neither."),
]


@pytest.mark.parametrize("window,message", WINDOW_REFUSALS)
def test_a_window_refusal_comes_through_the_dispatch_path(
    periods, session, window, message
):
    frames = _dispatch(
        session,
        {
            "panel_id": "results",
            "results_tab": "flows",
            "results_period": 2040,
            **window,
        },
    )
    refused = _refused(frames)
    assert len(refused) == 1, frames
    if message is None:  # a schema refusal may answer before the tool does
        assert refused[0] in {"invalid_navigation", "invalid_arguments"}, frames
    else:
        assert refused == ["invalid_navigation"]
        (error,) = [d for e, d in frames if e == "tool_error"]
        assert message in error["message"], error
        # the model reads the same words in its tool result
        assert message in str([d for e, d in frames if e == "tool_result"]), frames


@pytest.mark.parametrize(
    "args",
    [
        {"results_tab": "flows", "results_period": True},
        {"results_tab": "flows", "results_period": 2040.0},
        {"results_tab": "loadshape", "results_week": False},
        {"results_tab": "loadshape", "results_week": 0.0},
    ],
)
def test_a_non_integer_period_or_week_is_refused_through_dispatch(
    periods, session, args
):
    refused = _refused(_dispatch(session, {"panel_id": "results", **args}))
    assert len(refused) == 1 and refused[0] in {
        "invalid_navigation",
        "invalid_arguments",
    }, refused


def test_window_to_is_inclusive_as_the_route_takes_it(client, periods, session):
    """`to` is the last position shown: 1..1 in period 2040 (2 snapshots) is
    accepted and binds as the route's from=1&to=1; 0..2 is one past the end."""
    frames = _dispatch(
        session,
        {
            "panel_id": "results",
            "results_tab": "flows",
            "results_period": 2040,
            "window_from": 1,
            "window_to": 1,
        },
    )
    assert not [d for e, d in frames if e == "tool_error"], frames
    ack = _navigate(
        _turn(periods), "flows", results_period=2040, window_from=1, window_to=1
    )
    assert ack["source_binding"] == _shown(
        client, "flows", period=2040, **{"from": 1, "to": 1}
    )


def test_the_offer_is_the_routes_periods_of_and_weeks(monkeypatch, periods):
    """The tool checks against the very functions the routes read, so a project
    whose periods differ from the default is offered its own."""
    from services.results import energy_flows, load_shape

    monkeypatch.setattr(energy_flows, "periods_of", lambda network: [2025, 2045])
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel("results", results_tab="flows", results_period=2040)
    assert (
        refused.value.detail["message"]
        == "Energy flow offers periods 2025, 2045; pick one of them."
    )

    monkeypatch.undo()
    weeks = [{"key": "2031-W05"}, {"key": "2031-W06"}]
    monkeypatch.setattr(load_shape, "_stamps", lambda network, mask: object())
    monkeypatch.setattr(load_shape, "_weeks", lambda stamps: weeks)
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel("results", results_tab="loadshape", results_week=2)
    assert refused.value.detail["message"] == (
        "Load shape offers weeks 2031-W05 to 2031-W06 in period 2030 (week 0 to 1); "
        "pick one of them."
    )
    event = chat_tools.ui_open_panel("results", results_tab="loadshape", results_week=1)
    assert event["results_week"] == 1


def test_a_no_param_load_shape_navigation_says_showing(client, solved):
    turn = _turn(solved)
    turn.note_read("get_load_shape", chat_tools.DISPATCHERS["get_load_shape"](week=0))
    ack = _navigate(turn, "loadshape")
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "showing"
    assert out["read_scope"] == displayed_adapters.SUMMARY_SCOPE


@pytest.mark.parametrize("fixture", ["solved", "periods"])
def test_energy_flow_with_no_params_binds_as_on_master(request, fixture):
    """Master bound a no-param Energy flow navigation through the generic
    adapter path, `adapter.current()` with no arguments; this PR's period path
    must give the same bytes."""
    import json

    ctx = request.getfixturevalue(fixture)
    target = {"panel_id": "results", "results_tab": "flows"}
    master = displayed_adapters.for_target(target).current()
    ack = _navigate(_turn(ctx), "flows")
    assert master["status"] == "ok"
    assert json.dumps(ack["source_binding"], sort_keys=True) == json.dumps(
        master["binding"], sort_keys=True
    )


def test_params_outside_view_params_are_refused(solved):
    """A view param the named tab does not take binds nothing (VIEW_PARAMS)."""
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel(
            "results", results_tab="emissions", window_from=0, window_to=0
        )
    assert refused.value.detail["error_kind"] == "invalid_navigation"


@pytest.mark.parametrize("week", [False, True, 0.0, 1.5])
def test_a_non_integer_week_is_refused_where_weeks_exist(solved, session, week):
    """GK B (80) G4: on `solved` (one calendar week) the week type guard is
    reached; a bool or float week is refused as results_week, never taken as 0."""
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel("results", results_tab="loadshape", results_week=week)
    assert refused.value.detail["error_kind"] == "invalid_navigation"
    assert refused.value.detail["field"] == "results_week"
    assert refused.value.detail["message"].startswith("Load shape offers weeks ")
    frames = _dispatch(
        session,
        {"panel_id": "results", "results_tab": "loadshape", "results_week": week},
    )
    assert _refused(frames) in (["invalid_navigation"], ["invalid_arguments"]), frames


@pytest.mark.parametrize("tab,tool", TABS)
def test_an_unconfirmed_no_param_navigation_never_says_showing(periods, tab, tool):
    """GK B (80) ask 3, the server half: a no-param navigation binds the first
    period. When the tab renders another (a kept Horizon pin, or a period picked
    in the tab), the browser's ACK watcher finds a different rendered binding and
    sends no ACK (vitest `keeps a pinned Horizon period…`), so display() settles
    on "opened" even after a matching summary read."""
    turn = _turn(periods)
    turn.note_read(tool, chat_tools.DISPATCHERS[tool]())
    ack = _navigate(turn, tab)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened", out
