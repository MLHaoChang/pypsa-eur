"""
ALT-02 (assistant live tests, round one): after the user denied a card the
model sent the same call again (three cards for one denied action) and blamed
a per-turn limit that does not exist. The denial now says in words that the
user declined, and an identical call in the same turn gets no second card.
"""

from __future__ import annotations

import pypsa
import pytest

from harness import confirm, guards
from routers import memory as memory_router
from services import chat_service
from services.pypsa_service import PyPSAService
from tests.test_chat_e2e import (
    FakeAnthropicClient,
    _FakeFinalMessage,
    _FakeUsage,
    _text_block,
    _text_event,
    _tool_use_block,
    _tool_use_event,
)
from tests.test_guided_write_confirmation import GUIDED, _run

EDIT = {"component_class": "Bus", "name": "B1", "attrs": {"eh_poc": True}}
OTHER = {"component_class": "Bus", "name": "B2", "attrs": {"eh_poc": True}}


@pytest.fixture(params=[GUIDED, {"ui_mode": "expert"}], ids=["guided", "expert"])
def ui_context(request):
    return request.param


@pytest.fixture
def world(install_network):
    n = pypsa.Network()
    n.add("Bus", "B1")
    n.add("Bus", "B2")
    install_network(n, name=None)


def _call_turn(tool_use_id, args):
    return (
        [_tool_use_event(tool_use_id, "update_component", args)],
        _FakeFinalMessage(
            content=[_tool_use_block(tool_use_id, "update_component", args)],
            usage=_FakeUsage(),
        ),
    )


def _text_turn(text):
    return (
        [_text_event(text)],
        _FakeFinalMessage(content=[_text_block(text)], usage=_FakeUsage()),
    )


def _results(client):
    """Every tool result the model had received by its last request, in order."""
    return [
        b
        for m in client.calls[-1]["messages"]
        if isinstance(m["content"], list)
        for b in m["content"]
        if b.get("type") == "tool_result"
    ]


def _flag(bus):
    buses = PyPSAService.get_network().buses
    return bool(buses.at[bus, "eh_poc"]) if "eh_poc" in buses.columns else False


def test_a_denied_call_sent_again_gets_no_second_card_and_stops(world, ui_context):
    client = FakeAnthropicClient(
        [
            _call_turn("tu-1", EDIT),
            _call_turn("tu-2", EDIT),
            _call_turn("tu-3", EDIT),
            _text_turn("Not applied."),
        ]
    )
    session = chat_service.ChatSession()
    events, _ = _run(session, client, ui_context, ["deny"])
    assert [e for e, _ in events].count("tool_pending_confirmation") == 1
    first, second, third = _results(client)
    assert (
        first["is_error"]
        and first["content"] == f"confirmation_denied\n{confirm.USER_DECLINED}"
    )
    assert second["is_error"] and second["content"].startswith("confirmation_denied\n")
    assert "declined this exact call" in second["content"]
    assert third["is_error"] and third["content"].startswith("no_progress_stop\n")
    assert (
        memory_router._result_kind(first)
        == memory_router._result_kind(second)
        == "confirmation_denied"
    )
    errors = [d for e, d in events if e == "tool_error"]
    assert [d["error_kind"] for d in errors] == [
        "confirmation_denied",
        "confirmation_denied",
        "no_progress_stop",
    ]
    assert errors[1]["message"] == guards.DECLINED_AGAIN
    assert _flag("B1") is False


def test_another_call_after_a_denial_is_still_asked(world, ui_context):
    client = FakeAnthropicClient(
        [_call_turn("tu-1", EDIT), _call_turn("tu-2", OTHER), _text_turn("Done.")]
    )
    events, _ = _run(
        chat_service.ChatSession(), client, ui_context, ["deny", "approve"]
    )
    assert [e for e, _ in events].count("tool_pending_confirmation") == 2
    assert (_flag("B1"), _flag("B2")) == (False, True)


def test_the_same_call_is_asked_again_in_the_next_turn(world, ui_context):
    session = chat_service.ChatSession()
    _run(
        session,
        FakeAnthropicClient([_call_turn("tu-1", EDIT), _text_turn("Not applied.")]),
        ui_context,
        ["deny"],
    )
    client = FakeAnthropicClient([_call_turn("tu-2", EDIT), _text_turn("Applied.")])
    events, _ = _run(session, client, ui_context, ["approve"])
    assert [e for e, _ in events].count("tool_pending_confirmation") == 1
    assert _flag("B1") is True


def test_only_the_users_no_gets_the_sentence(world, monkeypatch):
    from harness import session as harness_session

    monkeypatch.setattr(harness_session, "CONFIRMATION_TTL_SECONDS", 0.2)
    client = FakeAnthropicClient(
        [_call_turn("tu-1", EDIT), _call_turn("tu-2", EDIT), _text_turn("Expired.")]
    )
    events, _ = _run(chat_service.ChatSession(), client, GUIDED, [])
    kinds = [d["error_kind"] for e, d in events if e == "tool_error"]
    assert kinds == [
        "confirmation_expired",
        "confirmation_expired",
    ]  # a lapsed card is asked again
    assert [r["content"] for r in _results(client)] == [
        "confirmation_expired",
        "confirmation_expired",
    ]
