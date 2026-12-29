"""
The chat asks you to choose when the chosen model profile can't be used.

Nothing answers in its place: the message goes to no model, and saving
something else keeps the choice.
"""

from __future__ import annotations

import json
import stat
import uuid

import pytest

from harness import loop
from services import llm_config
from tests.test_chat_profile_binding import _parse_sse
from tests.test_llm_settings_api import super_admin_client  # noqa: F401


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
        ({"active_profile_id": "", "profiles": []}, "was deleted"),
        ({"active_profile_id": 7, "profiles": []}, "saved choice"),
        ({"active_profile_id": "my-server", "profiles": {}}, "can't be read"),
        ("{not json", "can't be read"),
    ],
    ids=[
        "damaged-entry",
        "missing-entry",
        "deleted",
        "not-an-id",
        "no-list",
        "damaged-file",
    ],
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


def _save_a_role(client):
    return client.post(
        "/api/chat/settings/llm/roles",
        json={"role": "memory_analyzer", "profile_id": "anthropic-opus"},
    )


def _save_a_profile(client):
    body = {k: v for k, v in _entry(label="Another").items() if k != "id"}
    return client.put("/api/chat/settings/llm/profiles/another", json=body)


def _delete_a_profile(client):
    return client.delete("/api/chat/settings/llm/profiles/other")


@pytest.mark.parametrize("save", [_save_a_role, _save_a_profile, _delete_a_profile])
@UNUSABLE
def test_saving_something_else_keeps_the_choice(
    stored,
    reason,
    save,
    no_model,
    super_admin_client,  # noqa: F811
):
    listed = isinstance(stored, dict) and isinstance(stored["profiles"], list)
    if listed:
        stored = {**stored, "profiles": [*stored["profiles"], _entry(id="other")]}
    _store(stored)
    before = llm_config.profiles_path().read_bytes()
    resp = save(super_admin_client)
    after = llm_config.profiles_path().read_bytes()

    if listed and isinstance(stored["active_profile_id"], str):
        assert resp.status_code == 200, resp.text
        assert json.loads(after)["active_profile_id"] == stored["active_profile_id"]
        damaged = [e for e in stored["profiles"] if e["id"] == "my-server"]
        assert [
            e for e in json.loads(after)["profiles"] if e["id"] == "my-server"
        ] == damaged
    else:
        # The file doesn't say what was chosen, so nothing is written over it.
        assert after == before
        if save is _delete_a_profile and not listed:
            assert resp.status_code == 404
        else:
            assert resp.status_code == 409
            assert "Choose a model first" in resp.json()["detail"]
    assert reason in llm_config.active_problem()
    with pytest.raises(llm_config.ActiveProfileUnusableError):
        llm_config.resolve_legacy_model("a-model-of-that-profile")

    # Only choosing a model replaces the choice, and an unreadable file is kept.
    path = llm_config.profiles_path()
    path.chmod(0o644)
    llm_config.set_active("anthropic-opus")
    kept = [p for p in path.parent.iterdir() if p.name.startswith(path.name + ".")]
    if resp.status_code == 200:
        assert kept == []
    else:
        assert [p.read_bytes() for p in kept] == [before]
        assert stat.S_IMODE(kept[0].stat().st_mode) == 0o600
    save(super_admin_client)
    assert llm_config.resolve_active().id == "anthropic-opus"


def test_settings_nested_too_deeply_to_read(no_model, client):
    _store("[" * 200_000)
    assert (
        "can't be read"
        in client.get("/api/chat/profiles").json()["active_profile_problem"]
    )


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


@UNUSABLE
def test_the_memory_job_names_the_model_as_the_cause(no_model, stored, reason):
    from harness import dream

    _store(stored)
    assert dream._default_provider(None, None) == (None, "", dream.ERR_ANALYZER, None)


@UNUSABLE
def test_the_assistant_is_told_of_no_other_active_model(no_model, stored, reason):
    from harness import compose

    assert "Active model profile" in compose._profile_awareness_block()
    _store(stored)
    assert compose._profile_awareness_block() == ""


def test_a_run_can_be_looked_at_without_a_usable_model(no_model, monkeypatch):
    from routers import chat
    from services import run_monitor

    _store(DAMAGED)
    monkeypatch.setattr(run_monitor, "_task", lambda task_id: (None, {"run": {}}))
    monkeypatch.setattr(
        run_monitor, "view", lambda task_id, provider_ready: [task_id, provider_ready]
    )
    assert chat._run_view("t1") == ["t1", False]


def test_a_turn_without_a_profile_of_its_own_is_refused_too(no_model):
    from harness.session import ChatSession

    _store(DAMAGED)
    session = ChatSession(model="a-model-of-that-profile")
    frames = list(loop.run_turn(session, "hello"))
    errors = [p["error_kind"] for name, p in frames if name == "error"]
    assert errors == ["active_profile_unusable"]
    assert no_model == [] and not session.messages
