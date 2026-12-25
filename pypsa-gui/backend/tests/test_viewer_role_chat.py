# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Project viewer role, PR 2a: what the chat offers a viewer and tells the model.

A viewer is offered exactly the tools dispatch admits for them (one predicate,
`restrictions.role_admits`, GK B3 V5), on the Anthropic and the
OpenAI-compatible wire, and the system prompt carries the view-only fragment
(V6); an editor gets neither change.
"""

from __future__ import annotations

import json
import re
from importlib import import_module

import httpx
import pytest
from fastapi import HTTPException

from harness import catalogue, restrictions
from harness.compose import _VIEW_ONLY
from services.project_write_gate import KIND, MESSAGE, REFUSAL
from harness.providers.anthropic import AnthropicProvider
from harness.providers.openai_compat import OpenAICompatProvider
from services import chat_service, chat_tools, llm_config
from services.pypsa_service import PyPSAService
from tests import test_viewer_role_gate as gate
from tests.test_workflow_provider_parity import _anthropic_stream, _compatible_stream

# The viewer-role gate suite's fixtures, shared as module attributes.
as_user = gate.as_user
baseline = gate.baseline
helpers_state = gate.helpers_state
world = gate.world

_VIEW = {"mode": "standard", "revision": "r", "project_role": "view"}
_EDIT = {**_VIEW, "project_role": "edit"}


def _admitted(snapshot, tier) -> bool:
    try:
        restrictions.require_allowed(snapshot, tier)
    except HTTPException:
        return False
    return True


def test_the_offer_rule_is_the_dispatch_rule_over_the_whole_catalogue():
    names = [t["name"] for t in catalogue.TOOLS]
    assert names
    for name in names:
        tier = catalogue.safety_tier_for(name)
        for snapshot in (_VIEW, _EDIT, None):
            assert restrictions.role_admits(snapshot, tier) == _admitted(
                snapshot, tier
            ), name
    # An always-offered job control that stops work is a write: not for a viewer.
    assert catalogue.safety_tier_for("cancel_job") != "read"
    assert not restrictions.role_admits(_VIEW, catalogue.safety_tier_for("cancel_job"))


def test_view_only_reads_the_role_not_the_saved_rule():
    assert restrictions.view_only(_VIEW)
    assert restrictions.view_only({**_VIEW, "project_role": None})
    assert not restrictions.view_only(_EDIT)
    assert not restrictions.view_only({**_EDIT, "mode": "read_only"})
    assert not restrictions.view_only(None)


def test_the_view_only_fragment_names_no_tool():
    words = set(_VIEW_ONLY.replace(",", " ").replace(".", " ").split())
    assert not words & {t["name"] for t in catalogue.TOOLS}
    assert MESSAGE in _VIEW_ONLY, (
        "pvr 09: the model relays the viewer sentence verbatim"
    )
    assert "@" not in _VIEW_ONLY


def _system_text(body, anthropic) -> str:
    if anthropic:
        system = body.get("system", "")
        if isinstance(system, list):
            return "".join(block.get("text", "") for block in system)
        return system
    first = body["messages"][0]
    return first["content"] if first.get("role") == "system" else ""


def _turn(
    world,
    as_user,
    who,
    wire,
    first_call=None,
    out=None,
    every=False,
    access=None,
    last="turn_done",
):
    """One turn as `who`; returns every request body the provider got.

    With `first_call` (name, args) the model's first answer calls that tool,
    so the second body shows the offer rebuilt mid-turn. With `out` (a dict)
    the turn's frames and raw request bodies are kept there too; with `every`
    the model answers every request with that call (a new value each time), so
    the turn ends at the cap.
    """
    anthropic = wire == "anthropic"
    base_url = "https://api.anthropic.com" if anthropic else "https://api.openai.com/v1"
    model = "claude-sonnet-5" if anthropic else "gpt-6-luna"
    member = as_user(world[who])
    assert member.post(f"/api/projects/{world['project']}/activate").status_code == 200
    http_module = httpx
    if anthropic:
        import anthropic as sdk

        module = next(
            cls.__module__.split(".")[0]
            for cls in sdk.DefaultHttpxClient.__mro__
            if cls.__module__.split(".")[0] in ("httpx", "httpx2")
        )
        http_module = import_module(module)
    profile = llm_config.LLMProfile(
        id="viewer",
        label="Viewer test",
        preset="custom",
        wire="anthropic" if anthropic else "openai",
        base_url=base_url,
        model=model,
        tools=True,
        vision=False,
        auth="bearer",
        fallback_model=None,
        max_output_tokens=256,
    )
    llm_config.save_profiles([profile], profile.id)
    session = chat_service.ChatSession(model=model)
    session.profile_id, session.bound_wire = profile.id, profile.wire
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        name, args = (
            first_call if (first_call and (every or len(sent) == 1)) else (None, {})
        )
        if (
            every
        ):  # a fresh request each time, so the no-progress stop does not end it first
            args = {**args, "updates": {"marginal_cost": len(sent)}}
        stream = (
            _anthropic_stream(model, f"c{len(sent)}", name, args)
            if anthropic
            else _compatible_stream(f"c{len(sent)}", name, args)
        )
        return http_module.Response(
            200, headers={"content-type": "text/event-stream"}, content=stream
        )

    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(world[who])
    try:
        with http_module.Client(transport=http_module.MockTransport(respond)) as http:
            if anthropic:
                provider = AnthropicProvider(
                    sdk.Anthropic(
                        api_key="synthetic-key",
                        base_url=base_url,
                        http_client=http,
                        max_retries=0,
                    )
                )
            else:
                provider = OpenAICompatProvider(
                    base_url,
                    api_key="synthetic-key",
                    http_client=http,
                    token_param="max_tokens",
                )
            frames = list(
                chat_service.run_turn(
                    session,
                    "add a generator, then show me the results",
                    provider=provider,
                    access=access,
                )
            )
    finally:
        PyPSAService.reset_request_context(binding)
    if not every:
        assert frames[-1][0] == last, frames[-3:]
    if out is not None:
        out.update(frames=frames, bodies=sent, session=session)
    return [
        (
            {
                t["name"] if anthropic else t["function"]["name"]
                for t in body.get("tools", [])
            },
            _system_text(body, anthropic),
        )
        for body in sent
    ]


def _writes(offered) -> set:
    return {n for n in offered if catalogue.safety_tier_for(n) != "read"}


@pytest.mark.parametrize("wire", ["anthropic", "openai"])
def test_a_viewer_is_offered_only_read_tools_and_told_why(world, as_user, wire):
    [(offered, system)] = _turn(world, as_user, "viewer", wire)
    assert offered, "a viewer still gets the read tools"
    assert _writes(offered) == set()
    assert "cancel_job" not in offered
    assert system.endswith("\n" + _VIEW_ONLY)


@pytest.mark.parametrize("wire", ["anthropic", "openai"])
def test_an_editor_keeps_the_write_tools_and_no_view_only_line(world, as_user, wire):
    [(offered, system)] = _turn(world, as_user, "editor", wire)
    assert _writes(offered)
    assert _VIEW_ONLY not in system


@pytest.mark.parametrize("wire", ["anthropic", "openai"])
def test_the_view_only_line_is_appended_after_the_editors_prompt(world, as_user, wire):
    [(_, editor)] = _turn(world, as_user, "editor", wire)
    [(_, viewer)] = _turn(world, as_user, "viewer", wire)
    # Each session gets its own short confirmation-token salt; nothing else differs.
    salt = re.compile(r"<verb>:[0-9a-f]{6}")
    assert (
        salt.sub("<verb>:", viewer) == salt.sub("<verb>:", editor) + "\n" + _VIEW_ONLY
    )


@pytest.mark.parametrize("wire", ["anthropic", "openai"])
@pytest.mark.parametrize(
    "call",
    [
        ("find_capabilities", {"goal": "edit a generator"}),
        ("use_toolset", {"domain": "all"}),
    ],
)
def test_the_offer_rebuilt_mid_turn_stays_read_only_for_a_viewer(
    world, as_user, wire, call
):
    bodies = _turn(world, as_user, "viewer", wire, first_call=call)
    assert len(bodies) == 2, "the tool result went back to the model"
    for offered, _ in bodies:
        assert offered and _writes(offered) == set()


# ── LC-D22.viewer_role: the copilot's edit, undo and restore for a viewer ────


def test_a_viewers_copilot_edit_undo_and_restore_are_refused_and_change_nothing(
    world, as_user
):
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services.project_write_gate import KIND
    from tests import lc43_gates

    project_name = "Tool Baseline"
    # The project's own checkpoint, made by its owner before the viewer arrives.
    checkpoint = chat_tools.create_project_snapshot(project_name, "S0")
    viewer = as_user(world["viewer"])
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(world["viewer"])
    before = lc43_gates.state(world["path"])
    calls = [
        (
            "update_component",
            {
                "component_class": "Generator",
                "name": "G1",
                "updates": {"marginal_cost": 99},
            },
        ),
        ("undo_last", {}),
        (
            "restore_project_snapshot",
            {"name": project_name, "snapshot_id": checkpoint.id},
        ),
    ]
    try:
        for index, (name, args) in enumerate(calls):
            frames = list(
                dispatch_tool_call(
                    ChatSession(),
                    {"id": f"viewer-{index}", "name": name, "input": args},
                    [],
                )
            )
            errors = [d for e, d in frames if e == "tool_error"]
            assert errors and errors[0].get("error_kind") == KIND, (name, frames)
            assert not any(
                e in {"tool_pending_confirmation", "tool_running"} for e, _ in frames
            )
    finally:
        PyPSAService.reset_request_context(binding)
    assert lc43_gates.state(world["path"]) == before


@pytest.mark.parametrize("wire", ["anthropic", "openai"])
def test_the_view_only_line_comes_after_the_assurance_block(
    world, as_user, wire, monkeypatch
):
    from harness import assurance

    monkeypatch.setattr(assurance, "strict_configured", lambda: True)
    [(_, viewer)] = _turn(world, as_user, "viewer", wire)
    head, _, tail = viewer.rpartition("\n")
    assert tail == _VIEW_ONLY
    assert _VIEW_ONLY not in head


def test_the_chat_refusal_never_names_the_owner():
    """The refusal goes to the model provider: a snapshot that carried an owner email still gets the unnamed sentence."""
    from services.project_write_gate import MESSAGE

    with pytest.raises(HTTPException) as caught:
        restrictions.require_allowed({**_VIEW, "owner_email": "o@x.com"}, "write")
    assert caught.value.detail["message"] == MESSAGE
    assert "@" not in caught.value.detail["message"]


def test_a_routed_chat_result_never_carries_the_owner_email():
    """B2b: `_route` is the boundary every in-process chat tool call crosses."""
    from models.schemas import ProjectInfo
    from services import chat_tools

    out = chat_tools._without_owner_email(
        {
            "my_access": "view",
            "owner_email": "o@x.com",
            "rows": [{"owner_email": "o@x.com", "a": 1}],
        }
    )
    assert "owner_email" not in str(out)
    info = ProjectInfo.model_construct(owner_email="o@x.com", name="p")
    assert chat_tools._without_owner_email([info])[0].owner_email is None


def test_a_routed_view_only_refusal_is_unnamed():
    """B2a: a named refusal from a route reaches the model unnamed."""
    from services import chat_tools
    from services.project_write_gate import MESSAGE, refusal

    out = chat_tools._unnamed_view_only(refusal("o@x.com"))
    assert out.detail["message"] == MESSAGE
    other = HTTPException(404, {"error_kind": "x", "message": "o@x.com"})
    assert chat_tools._unnamed_view_only(other) is other


def test_route_applies_both_boundary_rules(world):
    from services import chat_tools
    from services.project_write_gate import MESSAGE, refusal

    def leaks():
        return {"owner_email": "o@x.com", "ok": True}

    def refuses():
        raise refusal("o@x.com")

    assert chat_tools._route(leaks) == {"ok": True}
    with pytest.raises(HTTPException) as caught:
        chat_tools._route(refuses)
    assert caught.value.detail["message"] == MESSAGE


# ── pvr 09: a viewer's chat knows its role ───────────────────────────────────

_EDIT_CALL = (
    "update_component",
    {"component_class": "Generator", "name": "G1", "updates": {"marginal_cost": 99}},
)


def _model_saw(body, anthropic) -> list:
    """Every tool_result content the provider was sent, as text."""
    seen = []
    for m in body["messages"]:
        content = m.get("content")
        if anthropic and isinstance(content, list):
            seen += [
                str(b.get("content")) for b in content if b.get("type") == "tool_result"
            ]
        elif not anthropic and m.get("role") == "tool":
            seen.append(str(content))
    return seen


@pytest.mark.parametrize("wire", ["anthropic", "openai"])
def test_a_viewers_edit_reads_the_view_only_sentence_not_tool_not_offered(
    world, as_user, wire, seeded_identity
):
    """Asked to edit, the model meets the plain unnamed reason, never `tool_not_offered`."""
    anthropic = wire == "anthropic"
    from tests import lc43_gates

    out: dict = {}
    as_user(world["viewer"])
    before, undo_before = lc43_gates.state(world["path"]), len(world["ctx"].undo.stack)
    _turn(world, as_user, "viewer", wire, _EDIT_CALL, out)
    errors = [d for e, d in out["frames"] if e == "tool_error"]
    assert [(d["error_kind"], d["message"]) for d in errors] == [(KIND, MESSAGE)]
    assert not any(
        e in {"tool_result", "tool_pending_confirmation", "tool_running"}
        for e, _ in out["frames"]
    ), "refused before the card and the handler"
    assert lc43_gates.state(world["path"]) == before, "the network is unchanged"
    assert len(world["ctx"].undo.stack) == undo_before, "nothing was pushed onto undo"
    assert _model_saw(out["bodies"][1], anthropic) == [REFUSAL]
    raw = json.dumps(out["bodies"])
    assert "tool_not_offered" not in raw
    assert seeded_identity["email"] not in raw, (
        "the owner's email never reaches the provider"
    )


def _dispatch_unoffered(world, who, name, offered=frozenset({"get_network_summary"})):
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession

    binding = PyPSAService.bind_request_context(world["ctx"])
    chat_tools.set_acting_user(world[who])
    results: list = []
    try:
        frames = list(
            dispatch_tool_call(
                ChatSession(model="m"),
                {"id": "t1", "name": name, "input": {}},
                results,
                offered_tool_names=set(offered),
            )
        )
    finally:
        PyPSAService.reset_request_context(binding)
    return frames, results


@pytest.mark.parametrize(
    "who, name",
    [
        ("editor", "update_component"),  # an editor: the C-1 refusal
        ("viewer", "no_such_tool_xyz"),  # an unknown name: no tier lookup decides
        (
            "viewer",
            "list_components",
        ),  # a read the role admits, left out of the toolset
    ],
)
def test_other_unoffered_calls_still_read_tool_not_offered(world, as_user, who, name):
    """Only a known tool the role keeps off the offer changes the words (GK B (78) 1)."""
    assert name != "list_components" or catalogue.safety_tier_for(name) == "read"
    as_user(world[who])
    frames, results = _dispatch_unoffered(world, who, name)
    assert [(e, d["error_kind"]) for e, d in frames] == [
        ("tool_error", "tool_not_offered")
    ]
    assert results == [
        {
            "type": "tool_result",
            "tool_use_id": "t1",
            "is_error": True,
            "content": "tool_not_offered",
        }
    ]


def test_a_viewers_mcp_write_tool_reads_the_view_only_sentence(
    world, as_user, monkeypatch
):
    """An admin-listed MCP tool the role keeps off the offer is a known tool too."""
    from harness import mcp_client

    monkeypatch.setattr(
        mcp_client,
        "tier_for",
        lambda _s, name: "write" if name == "mcp__srv__push" else None,
    )
    as_user(world["viewer"])
    frames, results = _dispatch_unoffered(world, "viewer", "mcp__srv__push")
    assert [(d["error_kind"], d["message"]) for _, d in frames] == [(KIND, MESSAGE)]
    assert results[0]["content"] == REFUSAL


def test_a_role_that_cannot_be_read_keeps_tool_not_offered(world, as_user, monkeypatch):
    """Fail closed: a raising role read never turns the refusal into a role claim."""
    from harness import loop

    def boom(_session):
        raise RuntimeError("role store down")

    monkeypatch.setattr(loop, "_role_snapshot", boom)
    as_user(world["viewer"])
    frames, results = _dispatch_unoffered(world, "viewer", "update_component")
    assert [d["error_kind"] for _, d in frames] == ["tool_not_offered"]
    assert results[0]["content"] == "tool_not_offered"


def test_a_viewers_repeated_edits_count_toward_the_turn_cap(
    world, as_user, monkeypatch
):
    """GK B (78) 2: the view-only refusal is counted like tool_not_offered, so a
    model that keeps asking to edit meets the per-turn cap and the turn ends."""
    from harness import budget

    monkeypatch.setattr(budget, "MAX_TOOL_CALLS_PER_TURN", 3)
    out: dict = {}
    _turn(world, as_user, "viewer", "anthropic", _EDIT_CALL, out, every=True)
    kinds = [d["error_kind"] for e, d in out["frames"] if e == "tool_error"]
    assert kinds == [KIND] * 3 + ["tool_call_cap_exceeded"], kinds
    assert ("session_done", {"reason": "tool_call_cap_exceeded"}) in out["frames"]
    assert len(out["bodies"]) == 4, "three refused edits, then the cap; the loop stops"
