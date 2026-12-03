"""AA 33: a Results navigation binds its own window and source at issue time.

Before, `navigation.issue` read each displayed-data tab's default view, so a
navigation to another window or source could only ACK the default and say
"opened". Now Dispatch, Storage cycling, Curtailment and Prices take the
navigate's window (Dispatch also its source), the ACK binds that view, and the
words say "showing" when the turn read the same payload. get_results reads the
whole horizon, so a narrower window ACKs but says "opened"; the source (and a
whole-horizon window) can say "showing".
"""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import pytest
from fastapi import HTTPException

from harness import navigation
from services import chat_tools
from tests.test_aa06_displayed_s3a import _ack_body, _outcome, _turn
from tests.test_aa06_displayed_s3b2 import _get, periods, solved, with_pf  # noqa: F401
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

WINDOW_TABS = ("dispatch", "storage", "curtailment", "prices")


def _navigate(turn, tab, **params):
    return navigation.issue(
        turn, {"kind": "navigate", "panel_id": "results", "results_tab": tab, **params}
    )


def _ack_ok(client, ack):
    response = client.post("/api/chat/ui-ack", json=_ack_body(ack))
    assert response.status_code == 200, response.text
    assert response.json()["verification"] == "browser_displayed_data"


@pytest.mark.parametrize("tab", WINDOW_TABS)
def test_a_window_navigation_binds_the_window_the_browser_fetches(client, solved, tab):
    ack = _navigate(_turn(solved), tab, window_from=1, window_to=2)
    shown = _get(client, tab, **{"from": 1, "to": 2}).json()["binding"]
    assert ack["source_binding"] == shown
    assert (shown["window_from"], shown["window_to"]) == (1, 2)
    _ack_ok(client, ack)


@pytest.mark.parametrize("tab", WINDOW_TABS)
def test_a_whole_horizon_window_binds_as_no_window(client, solved, tab):
    """The tab fetches the whole horizon with no bounds, so its binding is null."""
    n = len(solved.network.snapshots)
    ack = _navigate(_turn(solved), tab, window_from=0, window_to=n - 1)
    assert ack["source_binding"] == _get(client, tab).json()["binding"]
    assert ack["source_binding"]["window_from"] is None


@pytest.mark.parametrize(
    "fixture,tab",
    [("solved", tab) for tab in WINDOW_TABS]
    # The multi-period fixture has no storage, so Storage cycling binds nothing there.
    + [("periods", tab) for tab in WINDOW_TABS if tab != "storage"],
)
def test_a_whole_horizon_window_and_no_window_bind_alike(client, request, fixture, tab):
    """Both directions: an explicit whole-horizon window ACKs with the binding of
    a navigation that names no window, and the reverse. On a multi-period
    network the whole horizon spans periods, yet it is no window, so it binds."""
    solved = request.getfixturevalue(fixture)
    n = len(solved.network.snapshots)
    whole = _navigate(_turn(solved), tab, window_from=0, window_to=n - 1)
    plain = _navigate(_turn(solved), tab)
    assert whole["source_binding"] == plain["source_binding"]
    for issued, other in ((whole, plain), (plain, whole)):
        body = _ack_body(issued)
        body["source_binding"] = other["source_binding"]
        assert client.post("/api/chat/ui-ack", json=body).status_code == 200


def test_a_window_inside_one_investment_period_binds_it(client, periods):
    ack = _navigate(_turn(periods), "dispatch", window_from=2, window_to=3)
    assert (
        ack["source_binding"]
        == _get(client, "dispatch", **{"from": 2, "to": 3}).json()["binding"]
    )
    _ack_ok(client, ack)


def test_a_window_across_investment_periods_issues_no_ack(periods):
    """The Horizon filter cannot show it (its note says so), so the words stay
    "opened": no ACK binds a window the browser will not apply."""
    turn = _turn(periods)
    ack = _navigate(turn, "dispatch", window_from=1, window_to=2)
    assert ack is None
    assert navigation.display(turn, ack, wait=0) == {
        "verification": "submitted",
        "say": "opened",
    }


@pytest.mark.parametrize("tab", WINDOW_TABS)
def test_the_default_view_still_acks_when_the_browser_shows_a_window(
    client, solved, tab
):
    """A window-bound ACK is not the default view's: echoing the other is 409."""
    turn = _turn(solved)
    ack = _navigate(turn, tab, window_from=1, window_to=2)
    body = _ack_body(ack)
    body["source_binding"] = _get(client, tab).json()["binding"]
    assert client.post("/api/chat/ui-ack", json=body).status_code == 409
    assert _outcome(client, ack["action_id"]) == "submitted"


def test_an_ac_flow_navigation_binds_the_flow_and_a_flow_read_says_showing(
    client, with_pf
):
    """The non-default source: a read of the AC flow's generators is the
    generators part the tab shows at that source."""
    turn = _turn(with_pf)
    read = chat_tools.get_results(result_kind="generators", source="ac_pf")
    turn.note_read(
        "get_results", read, {"result_kind": "generators", "source": "ac_pf"}
    )
    ack = _navigate(turn, "dispatch", loadflow_source="ac_pf")
    assert ack["source_binding"]["source"] == "ac_pf"
    assert (
        ack["source_binding"]
        == _get(client, "dispatch", source="ac_pf").json()["binding"]
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == ("showing generators", ["generators"])


def test_an_lp_read_is_opened_at_the_ac_flow(client, with_pf):
    turn = _turn(with_pf)
    read = chat_tools.get_results(result_kind="generators")
    turn.note_read("get_results", read, {"result_kind": "generators"})
    ack = _navigate(turn, "dispatch", loadflow_source="ac_pf")
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


def test_the_tool_refuses_the_ac_flow_before_it_ran(solved):
    """The tab's own not-run words, never a silent fall-back to the LP dispatch."""
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel(
            "results", results_tab="dispatch", loadflow_source="ac_pf"
        )
    assert refused.value.detail == {
        "error_kind": "source_not_available",
        "field": "loadflow_source",
        "message": "The AC power flow has not run yet. Run it, or show the LP dispatch.",
    }


def test_the_tool_opens_the_ac_flow_once_it_ran(with_pf):
    event = chat_tools.ui_open_panel(
        "results", results_tab="dispatch", loadflow_source="ac_pf"
    )
    assert event["loadflow_source"] == "ac_pf"


def test_an_ac_flow_navigation_with_no_flow_refuses(solved):
    """No AC power flow on record: the view refuses, and so does the navigation."""
    with pytest.raises(HTTPException) as refused:
        _navigate(_turn(solved), "dispatch", loadflow_source="ac_pf")
    assert refused.value.detail["error_kind"] == "source_not_available"


@pytest.mark.parametrize(
    "tab,params",
    [
        ("storage", {"loadflow_source": "lopf"}),  # only Dispatch takes a source
        ("emissions", {"window_from": 0, "window_to": 1}),  # no window
        ("dispatch", {"window_from": 0}),  # half a window
        ("dispatch", {"highlight": {"component": "Line", "name": "x"}}),
    ],
)
def test_params_a_tab_does_not_take_issue_no_ack(solved, tab, params):
    assert _navigate(_turn(solved), tab, **params) is None


@pytest.mark.parametrize(
    "tab,params,field",
    [
        ("storage", {"loadflow_source": "lopf"}, "loadflow_source"),
        ("emissions", {"window_from": 0, "window_to": 1}, "window_from"),
        (
            "dispatch",
            {"highlight_branch": {"component": "Line", "name": "x"}},
            "highlight",
        ),
        ("dispatch", {"window_from": 0}, "window_from"),
        ("prices", {"window_from": 2, "window_to": 1}, "window_from"),
        ("curtailment", {"window_from": 0, "window_to": 99}, "window_from"),
    ],
)
def test_the_tool_refuses_params_a_tab_does_not_take(solved, tab, params, field):
    with pytest.raises(HTTPException) as refused:
        chat_tools.ui_open_panel("results", results_tab=tab, **params)
    assert refused.value.detail["error_kind"] == "invalid_navigation"
    assert refused.value.detail["field"] == field


@pytest.mark.parametrize("tab", WINDOW_TABS)
def test_the_tool_passes_a_window_to_the_browser(solved, tab):
    event = chat_tools.ui_open_panel(
        "results", results_tab=tab, window_from=0, window_to=1
    )
    assert (event["window_from"], event["window_to"]) == (0, 1)
    assert "highlight_facts" not in event


def test_a_narrow_window_acks_but_a_whole_horizon_read_says_opened(client, solved):
    turn = _turn(solved)
    turn.note_read(
        "get_results",
        chat_tools.get_results(result_kind="storage_dispatch"),
        {"result_kind": "storage_dispatch"},
    )
    ack = _navigate(turn, "storage", window_from=1, window_to=2)
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


def test_a_window_past_a_shrunk_axis_issues_no_ack(solved):
    n = len(solved.network.snapshots)
    assert _navigate(_turn(solved), "dispatch", window_from=0, window_to=n) is None
