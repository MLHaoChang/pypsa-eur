"""
The chat asks you to choose when the chosen model profile can't be used.

Nothing answers in its place: the message goes to no model, and saving
something else keeps the choice.
"""

from __future__ import annotations

import json
import uuid

import pytest

from harness import loop
from services import llm_config
from tests.test_chat_profile_binding import _parse_sse


def _entry(**overrides) -> dict:
    return {
        "id": "my-server",
        "label": "My server",
        "preset": "custom",
        "wire": "openai",
        "base_url": "http://localhost:9/v1",
        "model": "m",
        "tools": True,
        "vision": False,
        "auth": "none",
        **overrides,
    }


def _store(value) -> None:
    path = llm_config.profiles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        value if isinstance(value, str) else json.dumps(value), encoding="utf-8"
    )


DAMAGED = {
    "active_profile_id": "my-server",
    "profiles": [_entry(wire="wire-of-a-newer-version")],
}
UNUSABLE = pytest.mark.parametrize(
    "stored, reason",
    [
        (DAMAGED, "damaged or come from a newer version"),
        ({"active_profile_id": "gone", "profiles": []}, "no longer in the saved"),
        ({"active_profile_id": 7, "profiles": []}, "saved choice"),
        ({"active_profile_id": "my-server", "profiles": {}}, "can't be read"),
        ("{not json", "can't be read"),
    ],
    ids=["damaged-entry", "missing-entry", "not-an-id", "no-list", "damaged-file"],
)


@pytest.fixture
def no_model(monkeypatch, tmp_path):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-key")
    built = []

    def refuse(profile, client=None):
        built.append(profile.id)
        return None, "internal_error"

    monkeypatch.setattr(loop, "_provider_for_profile", refuse)
    return built


@UNUSABLE
def test_a_message_is_not_sent_and_the_reason_is_given(
    stored, reason, no_model, client
):
    _store(stored)
    chat = f"s-{uuid.uuid4()}"
    resp = client.post(
        "/api/chat/stream", json={"session_id": chat, "message": "hello"}
    )
    frames = _parse_sse(resp.content)
    errors = [p for name, p in frames if name == "error"]
    assert [e["error_kind"] for e in errors] == ["active_profile_unusable"]
    assert reason in errors[0]["message"]
    assert no_model == []

    # Choosing a model in the same chat works.
    resp = client.post(
        "/api/chat/stream",
        json={
            "session_id": chat,
            "profile_id": "anthropic-opus",
            "script": [{"type": "session_done"}],
        },
    )
    assert not [p for name, p in _parse_sse(resp.content) if name == "error"]


@UNUSABLE
def test_the_other_screens_say_so(stored, reason, no_model, client):
    _store(stored)
    health = client.get("/api/chat/health").json()
    assert health["active_profile"] is None and health["chat_ready"] is False
    listed = client.get("/api/chat/profiles").json()
    assert reason in listed["active_profile_problem"]
    assert listed["active_profile_id"] is None
    assert "anthropic-sonnet" in [p["id"] for p in listed["profiles"]]


def test_a_chat_that_already_has_a_model_keeps_it(no_model, client):
    client.post(
        "/api/chat/stream",
        json={
            "session_id": "s-bound",
            "profile_id": "anthropic-opus",
            "script": [{"type": "session_done"}],
        },
    )
    _store(DAMAGED)
    resp = client.post(
        "/api/chat/stream",
        json={
            "session_id": "s-bound",
            "script": [{"type": "session_done"}],
        },
    )
    assert not [p for name, p in _parse_sse(resp.content) if name == "error"]


def test_saving_something_else_keeps_the_choice(no_model):
    _store(DAMAGED)
    llm_config.set_role("memory_analyzer", "anthropic-opus")
    stored = json.loads(llm_config.profiles_path().read_text(encoding="utf-8"))
    assert stored["active_profile_id"] == "my-server"
    assert stored["profiles"] == DAMAGED["profiles"]
    with pytest.raises(llm_config.ActiveProfileUnusableError):
        llm_config.resolve_active()
    with pytest.raises(llm_config.ActiveProfileUnusableError):
        llm_config.resolve_legacy_model("a-model-of-that-profile")

    llm_config.set_active("anthropic-opus")
    assert llm_config.resolve_active().id == "anthropic-opus"


def test_nobody_chose_anything(no_model):
    assert llm_config.resolve_active().id == "anthropic-sonnet"
    _store({"profiles": []})
    assert llm_config.resolve_active().id == "anthropic-sonnet"
    assert llm_config.active_problem() is None


def test_the_profile_is_named_where_its_name_can_be_read(no_model, client):
    _store(DAMAGED)
    resp = client.post(
        "/api/chat/stream", json={"session_id": f"s-{uuid.uuid4()}", "message": "hello"}
    )
    (error,) = [p for name, p in _parse_sse(resp.content) if name == "error"]
    assert error["message"].startswith("“My server”: its saved settings are damaged")
    assert llm_config.active_problem().startswith(
        "The chosen model profile “My server” can't be used: its saved settings"
    )

    for label in (7, " "):
        _store({**DAMAGED, "profiles": [_entry(wire="newer", label=label)]})
        assert llm_config.active_problem().startswith(
            "The chosen model profile can't be used: its saved settings"
        )


def test_the_memory_job_names_the_model_as_the_cause(no_model):
    from harness import dream

    _store(DAMAGED)
    assert dream._default_provider(None, None) == (None, "", dream.ERR_ANALYZER, None)
