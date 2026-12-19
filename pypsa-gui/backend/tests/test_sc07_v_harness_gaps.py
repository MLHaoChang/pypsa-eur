"""
SC-07 V rows left partial in sc-07/record.md, harness half (issue 08).

Each test names its V row. Turns run through the real loop with the scripted
`FakeProvider` (no network, no key) on the D07 oracle project the integrated
journey uses; the scene and the flow are read back from their routes.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from harness import catalogue, compose
from harness.protocol import ProviderError
from harness.providers.fake import FakeProvider
from services import chat_service, chat_tools, llm_config
from services.site_scene import chat, store
from tests.test_sc07_integrated_journey import (
    ASSOCIATIONS,
    EXPECTED,
    NAME,
    SITE_HINT,
    _bound,
)
from tests import test_sc07_integrated_journey as _journey
from tests.test_site_scene_results import PLANT, _apply, _propose, _url, oracle_network

MODES = ("expert", "guided")

# Fixtures shared with their home module (assigned, not imported, so the
# test parameters that name them do not shadow an import).
scene = _journey.scene


def _session(monkeypatch):
    from harness import budget

    profile = llm_config.LLMProfile(
        id="sc07-v",
        label="SC-07 V rows",
        preset="custom",
        wire="anthropic",
        base_url="https://api.anthropic.com",
        model="claude-sonnet-5",
        tools=True,
        vision=False,
        auth="bearer",
        fallback_model=None,
        max_output_tokens=256,
    )
    llm_config.save_profiles([profile], profile.id)
    monkeypatch.setattr(budget, "MAX_STREAM_RETRIES", 0)
    session = chat_service.ChatSession(model=profile.model)
    session.profile_id, session.bound_wire = profile.id, profile.wire
    chat_tools.set_chat_session(session)
    return session


def _turn(session, message, fake, ui_context=None, decision="approve"):
    frames = []
    for event, data in chat_service.run_turn(
        session, message, provider=fake, ui_context=ui_context
    ):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], decision)
    return frames


def _say(text):
    return {"blocks": [{"type": "text", "text": text}]}


def _call(call_id, name, args):
    return {
        "blocks": [{"type": "tool_use", "id": call_id, "name": name, "input": args}]
    }


def _last_user_text(request):
    user = next(m for m in reversed(request.messages) if m["role"] == "user")
    content = user["content"]
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))


def _source(run_id, section):
    return {
        "panel": "results",
        "results_source": {
            "scope": "current",
            "project_id": "p",
            "source": "run",
            "run_id": run_id,
            "section": section,
        },
    }


def _flow(client):
    """GET /flow as bytes (G5): any change to a state, item or blocker shows."""
    r = client.get(f"/api/projects/{NAME}/flow")
    assert r.status_code == 200, r.text
    return r.content


def _untouched(client):
    """G3: the model fingerprint and revision, component counts, scene revision, previews."""
    from services import dirty_state, workflow_tools
    from services.pypsa_service import PyPSAService
    from services.site_scene import proposals

    ctx = PyPSAService.get_active_context()
    n = ctx.network
    return (
        workflow_tools._network_input_fingerprint(ctx),
        dirty_state.revision(ctx),
        {
            c: len(getattr(n, c))
            for c in (
                "buses",
                "loads",
                "links",
                "stores",
                "storage_units",
                "generators",
            )
        },
        client.get(_url()).json()["revision"],
        sorted((k[1], e["owner"], e["status"]) for k, e in proposals._entries.items()),
    )


# ── V62: each turn carries that turn's section and run, re-read ─────────────


def test_v62_a_section_or_run_change_refreshes_the_next_turns_context(
    client, scene, monkeypatch
):
    session = _session(monkeypatch)
    fake = FakeProvider([_say("One."), _say("Two.")])
    _turn(
        session, "What is this?", fake, {**_source("run-one", "loadflow"), **SITE_HINT}
    )
    _turn(session, "And this?", fake, {**_source("run-two", "dispatch"), **SITE_HINT})
    first, second = (_last_user_text(r) for r in fake.requests)
    assert "run-one" in first and "loadflow" in first
    assert "run-two" in second and "dispatch" in second
    assert "run-one" not in second and "loadflow" not in second
    # The Site lines are the server's read on each turn, never the hint's.
    assert "site 3d: revision: " in first and "site 3d: revision: " in second


# ── V63: a chat claim cannot complete a section ─────────────────────────────


def test_v63_no_chat_tool_reaches_a_route_that_ticks_the_flow():
    import main

    # The app's own routes that acknowledge (tick) flow items, read from the real app.
    from smoke.assistant_route_parity import app_routes

    ticking = {key for key in app_routes(main.app) if "/flow/ack" in key[1]}
    assert ticking, "the flow acknowledge routes moved: re-point this check"
    for name, routes in catalogue.TOOL_ROUTES.items():
        assert not ticking & {
            tuple(r) for r in routes if isinstance(r, (list, tuple))
        }, name


@pytest.mark.parametrize("mode", MODES)
def test_v63_an_assistant_claiming_a_section_done_leaves_the_flow_as_it_was(
    client, scene, monkeypatch, mode
):
    before = _flow(client)
    assert (
        b'"state":"complete"' not in before.replace(b" ", b"") or b"warning" in before
    )
    session = _session(monkeypatch)
    fake = FakeProvider(
        [
            _call("f1", "get_project_flow", {"name": NAME}),
            _call("f2", "advance_workflow", {"step": "site"}),
            _say("The Site section is complete and nothing blocks Run any more."),
        ]
    )
    frames = _turn(session, "Mark the Site section complete.", fake, {"ui_mode": mode})
    # The one tool that sounds like a tick is a skill-workflow step, refused here.
    assert [
        (d["tool_name"], d["error_kind"]) for e, d in frames if e == "tool_error"
    ] == [("advance_workflow", "no_active_workflow")]
    assert _flow(client) == before


# ── V66: a project switch strands the old guidance ──────────────────────────


def test_v66_after_a_project_switch_the_old_preview_cannot_be_applied_from_chat(
    client, scene, install_network, project_storage_dir
):
    rev = client.get(_url()).json()["revision"]
    prep = chat_tools.site_scene_prepare(
        "campus", "bind_targets", rev, {"associations": ASSOCIATIONS, "groups": [PLANT]}
    )
    old = project_storage_dir(NAME)
    install_network(oracle_network(), name="d07_other")
    assert (
        client.post(
            "/api/projects/d07_other", params={"force": True, "rebind": True}
        ).status_code
        == 200
    )
    with pytest.raises(HTTPException) as exc:
        chat_tools.site_scene_apply(**dict(prep["apply_with"]["args"]))
    assert exc.value.status_code == 404
    assert store.read_scene(old, "campus")["revision"] == rev
    assert not store.read_scene(old, "campus").get("associations")
    # The new project's own Site lines say nothing of the old one.
    shown = compose._format_ui_context(SITE_HINT)
    assert "site 3d: site: unavailable" in shown and "revision" not in shown


# ── V67: the provider dies mid-turn; the manual route still finishes ───────


@pytest.mark.parametrize("mode", MODES)
def test_v67_a_provider_lost_after_a_prepare_applies_nothing_and_the_routes_still_work(
    client, scene, monkeypatch, mode
):
    rev = client.get(_url()).json()["revision"]
    model, state, counts, _rev, previews = _untouched(client)
    session = _session(monkeypatch)
    fake = FakeProvider(
        [
            _call(
                "p1",
                "site_scene_prepare",
                {
                    "site_id": "campus",
                    "action": "bind_targets",
                    "base_revision": rev,
                    "inputs": {"associations": ASSOCIATIONS, "groups": [PLANT]},
                },
            ),
            ProviderError("upstream_error", "the provider went away"),
        ]
    )
    frames = _turn(session, "Map the buildings.", fake, {"ui_mode": mode, **SITE_HINT})
    events = [e for e, _ in frames]
    assert "error" in events and "tool_pending_confirmation" not in events
    assert client.get(_url()).json()["revision"] == rev and _bound(client) == ([], [])
    after = _untouched(client)
    assert after[:4] == (model, state, counts, rev)
    # The turn's one preview is still open, not applied; nothing else moved.
    (added,) = set(after[4]) - set(previews)
    assert added[2] == "ready" and set(previews) <= set(after[4])
    # By hand, through the routes, with no provider.
    _apply(
        client,
        _propose(
            client, "bind_targets", {"associations": ASSOCIATIONS, "groups": [PLANT]}
        ),
    )
    assert _bound(client) == EXPECTED


# ── V70: Guided and Expert get the same tools and the same scene card ──────


def test_v70_guided_and_expert_are_offered_the_same_tools(client, scene, monkeypatch):
    offered = {}
    for mode in MODES:
        session = _session(monkeypatch)
        fake = FakeProvider([_say("Hello.")])
        _turn(session, "Help me set up the site.", fake, {"ui_mode": mode, **SITE_HINT})
        offered[mode] = sorted(t["name"] for t in fake.requests[0].tools)
    assert offered["guided"] == offered["expert"]
    assert {"site_scene_read", "site_scene_prepare", "site_scene_apply"} <= set(
        offered["guided"]
    )


# ── V71: adopt is a declared UI pointer, not a held route ───────────────────


def test_v71_adopt_is_a_ui_pointer_under_its_owner_decision():
    from services.not_via_chat import NOT_VIA_CHAT
    from smoke import assistant_route_parity as parity

    key = ("POST", "/api/projects/{name}/sites/{site_id}/scene/adopt")
    decl = parity.load_declarations()
    (row,) = [r for r in decl["limitations"] if (r["method"], r["path"]) == key]
    assert row["reason"] == "ui-pointer" and row["decision"] == "SC07-ADOPT-1"
    assert parity._pointer_problems(key, row["decision"]) == []
    assert not any(
        (r.get("method"), r.get("path")) == key for r in decl.get("needs_tool", [])
    )
    (entry,) = [e for e in NOT_VIA_CHAT if key in e["routes"]]
    assert entry["page"] == "Site 3D"
    assert all(key not in routes for routes in catalogue.TOOL_ROUTES.values())


# ── V72: chat starts no scene worker ────────────────────────────────────────


def test_v72_chat_cannot_start_or_apply_a_scene_worker():
    from services.site_scene import verdicts

    assert not set(verdicts.OPTIONAL_ENGINE_ACTIONS) & set(chat.CHAT_ACTIONS)
    worker = ("POST", "/api/projects/{name}/sites/{site_id}/scene/blender-jobs")
    assert all(worker not in routes for routes in catalogue.TOOL_ROUTES.values())


# ── V92: a denied placement card leaves everything as it was ────────────────


@pytest.mark.parametrize("mode", MODES)
def test_v92_a_denied_battery_placement_writes_nothing(
    client, scene, monkeypatch, mode
):
    rev = client.get(_url()).json()["revision"]
    session = _session(monkeypatch)
    prep = chat_tools.site_scene_prepare(
        "campus",
        "place_existing",
        rev,
        {
            "placements": {
                "StorageUnit:n2_buffer": {"x": 10.0, "y": -10.0, "heading": 0}
            }
        },
    )
    assert prep["status"] == "ready"
    before = _untouched(client)
    fake = FakeProvider(
        [
            _call("a1", "site_scene_apply", dict(prep["apply_with"]["args"])),
            _say("Not placed."),
        ]
    )
    frames = _turn(
        session,
        "Place the buffer.",
        fake,
        {"ui_mode": mode, **SITE_HINT},
        decision="deny",
    )
    assert [e for e, _ in frames].count("tool_pending_confirmation") == 1
    # Everything is untouched but the denied card's own preview, which the Deny cancelled
    # (site-scene issue 11).
    after = _untouched(client)
    assert after[:-1] == before[:-1]
    assert [
        (p, o, "cancelled" if p == prep["proposal_id"] else st)
        for p, o, st in before[-1]
    ] == after[-1]
    assert (
        "StorageUnit:n2_buffer" not in client.get(_url()).json()["site"]["placements"]
    )
