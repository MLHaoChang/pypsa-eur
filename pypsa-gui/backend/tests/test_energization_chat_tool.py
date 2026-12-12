# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""template-e2e 02: `set_energization_period`, chat's way to Guided section 3's
per-period connection drawer. It goes through `PUT /api/projects/{name}/flow/energization`
(the same handler, its validation, refusals and write rules); a viewer is refused
before dispatch. The route itself is pinned in `test_energization_route.py`."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException

from harness import catalogue
from services import chat_tools
from services.adequacy import energization as E
from tests import test_viewer_role_gate as gate
from tests.test_energization_route import AS_BUILT, LINK, _create, _row

TOOL = "set_energization_period"

as_user = gate.as_user
baseline = gate.baseline
helpers_state = gate.helpers_state
world = gate.world


def _give_a_schedule(network) -> dict:
    """A flat 20 MW schedule on `LINK` of the baseline network, so a refused
    write is refused by its gate and not for want of a schedule. Returns the
    schedule as `by_period` reads it."""
    if LINK not in network.links.index:
        network.add(
            "Link",
            LINK,
            bus0=network.buses.index[0],
            bus1=network.buses.index[0],
            p_nom=50.0,
        )
    network.links_t[E.ATTR] = pd.DataFrame(
        20.0, index=network.snapshots, columns=[LINK]
    )
    schedule = (E.by_period(network, LINK) or {}).get("by_period")
    assert schedule and all(v == 20.0 for v in schedule.values()), schedule
    return schedule


def _call(**args):
    """The dispatcher, in-process, in the project's own context: the context a
    chat turn binds for the open project (the HTTP request's is gone)."""
    from services.pypsa_service import PyPSAService

    ctx = next(
        c
        for c in list(PyPSAService._contexts.values())
        if c.loaded_project == args["name"]
    )
    binding = PyPSAService.bind_request_context(ctx)
    try:
        return chat_tools.DISPATCHERS[TOOL](**args)
    finally:
        PyPSAService.reset_request_context(binding)


def test_the_tool_is_a_write_on_the_energization_route():
    assert catalogue.safety_tier_for(TOOL) == "write"
    assert catalogue.TOOL_ROUTES[TOOL] == [
        ("PUT", "/api/projects/{name}/flow/energization")
    ]
    # The handler takes its own undo step and edit-counter bump: the loop must
    # not add a second of either.
    assert not catalogue.tool_edits_network(TOOL)
    assert TOOL not in chat_tools.UNDO_CAPTURED_TOOLS


def test_chat_sets_one_period_as_the_drawer_does(client, tmp_projects_dir):
    from services import change_log_service

    name = _create(client, "eh_datacenter_staged", "staged02c")
    info = client.get("/api/network/undo/info").json()
    out = _call(name=name, link=LINK, period=2030, mw=30)
    assert (
        out["message"]
        == f"The energized capacity of {LINK} for 2030 is now 30 MW (was 55 MW)."
    )
    assert out["period"] == "2030" and out["note"] is None and "series" not in out
    after = client.get("/api/network/undo/info").json()
    assert after["depth"] == info["depth"] + 1  # one undo step
    assert after["network_revision"] > info["network_revision"]
    assert after["unsaved"] is True
    assert change_log_service.get_all()[0]["description"] == out["message"]
    assert _row(client, name)["energization"][0]["by_period"] == {
        **AS_BUILT,
        "2030": 30.0,
    }


def test_chat_names_the_rating_it_does_not_raise(client, tmp_projects_dir):
    name = _create(client, "eh_datacenter_staged", "staged02c_rating")
    out = _call(name=name, link=LINK, period="2035", mw=500)
    assert out["note"] and "doesn't raise the link's capacity" in out["note"]
    assert out["message"].endswith(out["note"])


@pytest.mark.parametrize(
    ("args", "kind"),
    [
        ({"link": LINK, "period": 2030}, "energization_invalid_request"),  # no mw
        ({"link": "", "period": 2030, "mw": 10}, "energization_invalid_request"),
        ({"link": LINK, "period": 2030, "mw": True}, "energization_invalid_mw"),
        ({"link": LINK, "period": 2030, "mw": float("nan")}, "energization_invalid_mw"),
        ({"link": LINK, "period": 2030, "mw": 0}, "energization_invalid_mw"),
        ({"link": LINK, "period": 2030, "mw": float("inf")}, "energization_invalid_mw"),
        ({"link": LINK, "period": 2030, "mw": "ten"}, "energization_invalid_mw"),
        (
            {"link": "no_such_link", "period": 2030, "mw": 10},
            "energization_no_schedule",
        ),
        ({"link": LINK, "period": 2099, "mw": 10}, "energization_unknown_period"),
    ],
)
def test_each_refusal_is_the_routes_typed_422_and_writes_nothing(
    client, tmp_projects_dir, args, kind
):
    name = _create(client, "eh_datacenter_staged", f"staged02c_{kind}")
    info = client.get("/api/network/undo/info").json()
    with pytest.raises(HTTPException) as exc:
        _call(name=name, **args)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == kind
    assert client.get("/api/network/undo/info").json() == info
    assert _row(client, name)["energization"][0]["by_period"] == AS_BUILT


def test_chat_is_refused_when_the_project_is_not_the_open_one(client, tmp_projects_dir):
    """The route's open-project rule holds on the chat path: called outside the
    project's context, nothing is written."""
    name = _create(client, "eh_datacenter_staged", "staged02c_closed")
    with pytest.raises(HTTPException) as exc:
        chat_tools.DISPATCHERS[TOOL](name=name, link=LINK, period=2030, mw=30)
    assert exc.value.status_code == 409
    assert exc.value.detail["error_kind"] == "flow_project_not_open"
    assert _row(client, name)["energization"][0]["by_period"] == AS_BUILT


def _in_context(name, run):
    from services.pypsa_service import PyPSAService

    ctx = next(
        c for c in list(PyPSAService._contexts.values()) if c.loaded_project == name
    )
    binding = PyPSAService.bind_request_context(ctx)
    try:
        return run()
    finally:
        PyPSAService.reset_request_context(binding)


def test_the_edit_card_shows_old_to_new_and_reads_back_the_write(
    client, tmp_projects_dir
):
    from harness import edit_card

    assert edit_card.is_edit(TOOL) and TOOL in edit_card.SETTINGS_EDITS
    name = _create(client, "eh_datacenter_staged", "staged02c_card")
    args = {"name": name, "link": LINK, "period": 2030, "mw": 30}
    card = _in_context(name, lambda: edit_card.preview(TOOL, args, with_state=False))
    (row,) = card["rows"]
    assert (row["old"], row["new"], row["unit"], row["field"]) == (
        55.0,
        30.0,
        "MW",
        "energization.2030",
    )
    assert card["section"]["id"] == "connection" and card["complete"] is True
    assert card["says"] == f"{LINK} energized capacity for 2030 55 → 30 MW"
    # The preview writes nothing.
    assert _row(client, name)["energization"][0]["by_period"] == AS_BUILT
    _call(**args)
    assert (
        _in_context(name, lambda: edit_card.receipt(card, args))["outcome"]
        == "verified"
    )


@pytest.mark.parametrize(
    ("args", "kind"),
    [
        ({"link": LINK, "period": 2030}, "energization_invalid_request"),
        ({"period": 2030, "mw": 5}, "energization_invalid_request"),
        ({"link": LINK, "period": 2030, "mw": -1}, "energization_invalid_mw"),
        ({"link": LINK, "period": 2099, "mw": 5}, "energization_unknown_period"),
    ],
)
def test_the_card_refuses_as_the_route_does(client, tmp_projects_dir, args, kind):
    from harness import edit_card

    name = _create(client, "eh_datacenter_staged", f"staged02c_card_{kind}")
    with pytest.raises(HTTPException) as exc:
        _in_context(
            name,
            lambda: edit_card.preview(TOOL, {"name": name, **args}, with_state=False),
        )
    assert exc.value.detail["error_kind"] == kind


def test_a_viewer_is_refused_before_dispatch_and_nothing_changes(world, as_user):
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services.project_write_gate import KIND
    from services.pypsa_service import PyPSAService
    from tests import lc43_gates

    viewer = as_user(world["viewer"])
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    schedule = _give_a_schedule(world["ctx"].network)
    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(world["viewer"])
    before = lc43_gates.state(world["path"])
    try:
        frames = list(
            dispatch_tool_call(
                ChatSession(),
                {
                    "id": "viewer-energization",
                    "name": TOOL,
                    "input": {
                        "name": "Tool Baseline",
                        "link": LINK,
                        "period": "all",
                        "mw": 5,
                    },
                },
                [],
            )
        )
    finally:
        PyPSAService.reset_request_context(binding)
    errors = [d for e, d in frames if e == "tool_error"]
    assert errors and errors[0].get("error_kind") == KIND, frames
    assert not any(
        e in {"tool_pending_confirmation", "tool_running"} for e, _ in frames
    )
    assert lc43_gates.state(world["path"]) == before
    # The refusal is the gate's, not "no schedule": the schedule was there and is untouched.
    assert (E.by_period(world["ctx"].network, LINK) or {}).get("by_period") == schedule


def test_the_edit_card_carries_the_plan_note_above_the_rating(client, tmp_projects_dir):
    from harness import edit_card

    name = _create(client, "eh_datacenter_staged", "staged56_card_note")
    plain = _in_context(
        name,
        lambda: edit_card.preview(
            TOOL,
            {"name": name, "link": LINK, "period": 2030, "mw": 30},
            with_state=False,
        ),
    )
    assert [r["role"] for r in plain["rows"]] == ["typed"]
    args = {"name": name, "link": LINK, "period": 2035, "mw": 500}
    card = _in_context(name, lambda: edit_card.preview(TOOL, args, with_state=False))
    typed, note = card["rows"]
    assert (typed["role"], typed["new"]) == ("typed", 500.0)
    assert (
        note["role"] == "note" and "doesn't raise the link's capacity" in note["note"]
    )
    # The note is not a write: the receipt still verifies.
    _call(**args)
    assert (
        _in_context(name, lambda: edit_card.receipt(card, args))["outcome"]
        == "verified"
    )


def test_a_period_that_varies_is_refused_through_chat_and_writes_nothing(
    client, tmp_projects_dir
):
    from services.pypsa_service import PyPSAService

    name = _create(client, "eh_datacenter_staged", "staged56_not_flat")
    ctx = next(
        c for c in list(PyPSAService._contexts.values()) if c.loaded_project == name
    )
    with PyPSAService.get_lock():
        frame = E.energization_frame(ctx.network)
        rows = np.flatnonzero(frame.index.get_level_values(0) == 2035)
        frame.iloc[rows[:5], 0] = 30.0
        frame.iloc[rows[5:], 0] = 40.0
    info = client.get("/api/network/undo/info").json()
    with pytest.raises(HTTPException) as exc:
        _call(name=name, link=LINK, period=2035, mw=35)
    assert exc.value.status_code == 422
    assert exc.value.detail == {
        "error_kind": "energization_period_not_flat",
        "message": "2035 varies 30–40 MW: set it on the network.",
    }
    assert client.get("/api/network/undo/info").json() == info


def test_an_envelope_that_lists_the_tool_admits_its_card_within_bounds(
    client, tmp_projects_dir
):
    """Issue 56 (a): the grant records the period's MW (`at_grant`), so the
    card of an in-bounds edit matches and one outside the bounds does not."""
    from harness import edit_card
    from services import run_envelope as R
    from services.pypsa_service import PyPSAService

    name = _create(client, "eh_datacenter_staged", "staged56_envelope")
    ctx = next(
        c for c in list(PyPSAService._contexts.values()) if c.loaded_project == name
    )
    edit = {
        "tool": TOOL,
        "target": {"component": "Settings", "name": LINK, "attr": "energization.2030"},
        "bounds": {"min": 10, "max": 60},
    }
    R._check_edit(edit)
    at_grant = R._instances(ctx, edit)
    assert at_grant == {LINK: 55.0}
    envelope = {"edits": [dict(edit, at_grant=at_grant)]}

    def card(mw, period=2030):
        args = {"name": name, "link": LINK, "period": period, "mw": mw}
        return _in_context(
            name, lambda: edit_card.preview(TOOL, args, with_state=False)
        )

    assert R._match_edit(envelope, TOOL, card(30)) is None
    assert R._match_edit(envelope, TOOL, card(70)) == "out_of_bounds"
    assert R._match_edit(envelope, TOOL, card(30, period=2035)) == "outside_entry"


def _grant_ctx(client, label):
    """A staged project's context and an edit entry for `energization.<period>`."""
    from services.pypsa_service import PyPSAService

    name = _create(client, "eh_datacenter_staged", f"staged56_{label}")
    ctx = next(
        c for c in list(PyPSAService._contexts.values()) if c.loaded_project == name
    )

    def edit(period="2030", glob=LINK, **bounds):
        return {
            "tool": TOOL,
            "target": {
                "component": "Settings",
                "name": glob,
                "attr": f"energization.{period}",
            },
            "bounds": bounds or {"min": 1},
        }

    return name, ctx, edit


def test_the_grant_records_each_periods_mw_not_the_rating(client, tmp_projects_dir):
    from services import run_envelope as R

    _, ctx, edit = _grant_ctx(client, "per_period")
    assert float(ctx.network.links.at[LINK, "p_nom"]) != 15.0
    assert R._instances(ctx, edit("2027")) == {LINK: 15.0}
    assert R._instances(ctx, edit("2030")) == {LINK: 55.0}
    assert R._instances(ctx, edit("2099")) == {LINK: None}  # no such period: no value


def test_a_varying_period_is_granted_with_no_value_so_a_relative_bound_refuses(
    client, tmp_projects_dir
):
    from harness import edit_card
    from services import run_envelope as R
    from services.pypsa_service import PyPSAService

    name, ctx, edit = _grant_ctx(client, "varies")
    with PyPSAService.get_lock():
        frame = E.energization_frame(ctx.network)
        rows = np.flatnonzero(frame.index.get_level_values(0) == 2035)
        frame.iloc[rows[:5], 0] = 30.0
        frame.iloc[rows[5:], 0] = 40.0
    entry = edit("2035", rel=0.5)
    assert R._instances(ctx, entry) == {LINK: None}
    # The period is flat again (as the network is edited), but was not at the grant.
    with PyPSAService.get_lock():
        frame.iloc[rows, 0] = 35.0
    card = _in_context(
        name,
        lambda: edit_card.preview(
            TOOL,
            {"name": name, "link": LINK, "period": 2035, "mw": 35},
            with_state=False,
        ),
    )
    envelope = {"edits": [dict(entry, at_grant={LINK: None})]}
    assert R._match_edit(envelope, TOOL, card) == "out_of_bounds"


def test_the_grant_matches_the_glob_per_scheduled_link_only(client, tmp_projects_dir):
    from services import run_envelope as R
    from services.pypsa_service import PyPSAService

    _, ctx, edit = _grant_ctx(client, "glob")
    n = ctx.network
    with PyPSAService.get_lock():
        n.add(
            "Link",
            "grid_extra",
            bus0=n.links.at[LINK, "bus0"],
            bus1=n.links.at[LINK, "bus1"],
            p_nom=10.0,
        )
        frame = E.energization_frame(n)
        frame["grid_extra"] = 7.0
        frame["ghost"] = 9.0  # a column with no Link
        n.add(
            "Link",
            "unscheduled",
            bus0=n.links.at[LINK, "bus0"],
            bus1=n.links.at[LINK, "bus1"],
            p_nom=10.0,
        )
    assert R._instances(ctx, edit("2030", glob="grid_*")) == {
        LINK: 55.0,
        "grid_extra": 7.0,
    }
    assert R._instances(ctx, edit("2030", glob=LINK)) == {LINK: 55.0}
    assert R._instances(ctx, edit("2030", glob="*")) == {LINK: 55.0, "grid_extra": 7.0}
    assert R._instances(ctx, edit("2030", glob="nothing_*")) == {}
    assert R._instances(ctx, edit("2030", glob="unscheduled")) == {}
    assert R._instances(ctx, edit("2030", glob="ghost")) == {}


def test_a_network_without_a_schedule_grants_nothing(client, tmp_projects_dir):
    from services import run_envelope as R

    _, ctx, edit = _grant_ctx(client, "none")
    del ctx.network.links_t[E.ATTR]
    assert E.energization_frame(ctx.network) is None
    assert R._instances(ctx, edit("2030")) == {}


def test_only_a_settings_energization_edit_reads_the_schedule(client, tmp_projects_dir):
    from services import run_envelope as R

    _, ctx, edit = _grant_ctx(client, "target_kind")
    other_class = edit("2030")
    other_class["target"]["component"] = (
        "Link"  # not a Settings edit: a Link has no such column
    )
    other_attr = edit("2030")
    other_attr["target"]["attr"] = (
        "source"  # a Settings value that is not a schedule period
    )
    assert R._instances(ctx, edit("2030")) == {LINK: 55.0}
    assert R._instances(ctx, other_class) == {
        LINK: None
    }  # the generic read, not the schedule
    assert R._instances(ctx, other_attr) == {}
