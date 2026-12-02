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
    assert (binding["period"], binding["window_from"], binding["window_to"]) == (2040, 1, 1)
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
def test_no_window_binds_as_the_browser_fetches_the_whole_period(client, periods, tab, _tool):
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
    turn.note_read("get_load_shape", chat_tools.DISPATCHERS["get_load_shape"](view="week", week=0))
    ack = _navigate(turn, "loadshape", results_week=0)
    assert ack["source_binding"] == _shown(client, "loadshape", week=0)
    _ack_ok(client, ack)
    assert navigation.display(turn, ack, wait=0)["say"] == "showing"


def test_the_events_carry_the_view_to_the_browser(periods):
    event = chat_tools.ui_open_panel(
        "results", results_tab="loadshape", results_period=2030, window_from=1, window_to=1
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
            {"results_tab": "flows", "results_period": 2040, "window_from": 0, "window_to": 2},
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
