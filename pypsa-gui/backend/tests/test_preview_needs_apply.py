"""
ALT-01 (assistant live tests, round one): in Guided the model stored a preview,
never called apply_project_changes and asked the user to confirm a card that
did not exist. A turn that would end on such a preview gets one app note and
one more round.
"""

from __future__ import annotations

import collections

import pytest

from harness import edit_routing, history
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
from tests.test_project_changes_multi import mixed  # noqa: F401

CHANGES = [
    {
        "component_class": "Line",
        "names": ["L1", "L2"],
        "attribute": "s_nom",
        "operation": {"scale": 2},
    }
]


@pytest.fixture
def world(mixed):  # noqa: F811
    return mixed[1]


def _costs():
    lines = PyPSAService.get_network().lines
    return [float(lines.at["L1", "s_nom"]), float(lines.at["L2", "s_nom"])]


def _tool_turn(tool_use_id, name, args):
    return (
        [_tool_use_event(tool_use_id, name, args)],
        _FakeFinalMessage(
            content=[_tool_use_block(tool_use_id, name, args)], usage=_FakeUsage()
        ),
    )


def _text_turn(text):
    return (
        [_text_event(text)],
        _FakeFinalMessage(content=[_text_block(text)], usage=_FakeUsage()),
    )


def _notes(client):
    """The app notes in the last request the model received."""
    return [
        m["content"] for m in client.calls[-1]["messages"] if history.is_app_note(m)
    ]


class _ApplyFromPreview(FakeAnthropicClient):
    """A model that, told so by the app note, applies the preview it stored."""

    def __init__(self):
        super().__init__([])
        self.seen = []

    def _next_turn(self, **kwargs):
        step = len(self.calls) + 1
        if step == 1:
            turn = _tool_turn("tu-p", "preview_project_changes", {"changes": CHANGES})
        elif step == 2:
            turn = _text_turn(
                "The preview is ready. Please confirm the card to apply it."
            )
        elif step == 3:
            self.seen.append(history.is_app_note(kwargs["messages"][-1]))
            result = next(
                b
                for m in kwargs["messages"]
                if isinstance(m["content"], list)
                for b in m["content"]
                if b.get("type") == "tool_result"
            )
            preview_id = (
                str(result["content"]).split('"preview_id": "')[1].split('"')[0]
            )
            turn = _tool_turn(
                "tu-a", "apply_project_changes", {"preview_id": preview_id}
            )
        else:
            turn = _text_turn("Applied.")
        self._turns = [turn]
        return super()._next_turn(**kwargs)


@pytest.mark.parametrize("ui_context", [GUIDED, None], ids=["guided", "expert"])
def test_a_turn_that_ends_on_a_preview_gets_the_card(world, ui_context):
    client = _ApplyFromPreview()
    events, pending = _run(world, client, ui_context, ["approve"], observe=_costs)
    cards = [p for e, p in events if e == "tool_pending_confirmation"]
    assert [c["tool_name"] for c in cards] == ["apply_project_changes"]
    assert pending == [[300.0, 300.0]]  # nothing moved before the approval
    assert _costs() == [600.0, 600.0]
    assert client.seen == [True] and len(client.calls) == 4


def test_the_note_is_sent_once_and_changes_nothing(world):
    client = FakeAnthropicClient(
        [
            _tool_turn("tu-p", "preview_project_changes", {"changes": CHANGES}),
            _text_turn("Here is what would change."),
            _text_turn("Nothing was changed and no card is open."),
        ]
    )
    events, _ = _run(world, client, GUIDED, [])
    assert len(client.calls) == 3
    assert _notes(client) == [
        f"{history.APP_NOTE_PREFIX} {edit_routing.PREVIEW_NOT_APPLIED}"
    ]
    assert "tool_pending_confirmation" not in [e for e, _ in events]
    assert _costs() == [300.0, 300.0]
    assert [e for e, _ in events].count("turn_done") == 1
    # One bubble holds both answers on the page: a blank line parts them.
    text = "".join(p["delta"] for e, p in events if e == "token")
    assert (
        text == "Here is what would change.\n\nNothing was changed and no card is open."
    )


def test_no_note_when_the_preview_was_applied_or_refused(world):
    refused = [
        {
            "component_class": "Line",
            "names": ["nobody"],
            "attribute": "s_nom",
            "value": 1,
        }
    ]
    client = FakeAnthropicClient(
        [
            _tool_turn("tu-p", "preview_project_changes", {"changes": refused}),
            _text_turn("That line does not exist."),
        ]
    )
    _run(world, client, GUIDED, [])
    assert len(client.calls) == 2 and _notes(client) == []


def test_the_preview_result_says_that_no_card_is_shown(world):
    from services import chat_tools

    out = chat_tools.DISPATCHERS["preview_project_changes"](changes=CHANGES)
    assert "shows the user no confirmation card" in out["note"]
    assert "call apply_project_changes with this preview_id now" in out["next"]


def test_preview_waits_opens_on_a_stored_preview_and_closes_on_an_apply_call():
    preview = {"id": "a", "name": edit_routing.PREVIEW}
    apply = {"id": "b", "name": edit_routing.APPLY}
    assert edit_routing.preview_waits(False, [preview], [{"tool_use_id": "a"}]) is True
    assert (
        edit_routing.preview_waits(
            False, [preview], [{"tool_use_id": "a", "is_error": True}]
        )
        is False
    )
    assert (
        edit_routing.preview_waits(
            True, [apply], [{"tool_use_id": "b", "is_error": True}]
        )
        is False
    )
    assert (
        edit_routing.preview_waits(
            True, [{"id": "c", "name": "get_network_summary"}], []
        )
        is True
    )
    assert edit_routing.preview_waits(False, [preview, apply], []) is False


def test_an_app_note_starts_no_turn_and_is_trimmed_with_its_turn():
    note = {"role": "user", "content": f"{history.APP_NOTE_PREFIX} x"}
    assert history.is_app_note(note) and not history._is_turn_start(note)
    assert not history.is_app_note({"role": "assistant", "content": note["content"]})
    assert history._is_turn_start({"role": "user", "content": "x"})
    messages = collections.deque(
        [
            {"role": "user", "content": "double it"},
            {"role": "assistant", "content": "preview"},
            note,
            {"role": "assistant", "content": "done"},
            {"role": "user", "content": "next"},
        ]
    )
    assert history._drop_oldest_turn_group(messages) is True
    assert list(messages) == [{"role": "user", "content": "next"}]


def test_a_later_checked_turn_does_not_read_the_note_as_the_users_words():
    import types

    from harness import assurance

    note = {
        "role": "user",
        "content": f"{history.APP_NOTE_PREFIX} {edit_routing.PREVIEW_NOT_APPLIED}",
    }
    asked = {"role": "user", "content": "double it"}
    seed = assurance.Turn.history_seed(types.SimpleNamespace(owner=None), [asked, note])
    assert seed == [asked]
