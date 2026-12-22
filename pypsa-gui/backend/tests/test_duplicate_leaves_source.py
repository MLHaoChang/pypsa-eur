# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""Duplicating a project never changes the source.

The wizard's Duplicate is `load(source)` then `save(copy, rebind=true)`. That
save used to MOVE `chat.jsonl` out of the source, so anyone who could open a
shared project, a viewer included, took its chat history away from everyone.
"""

import json
import shutil
import uuid
from pathlib import Path

import pytest

from db.models import Project
from services import project_registry
from tests.test_viewer_role_gate import (  # noqa: F401 - fixtures
    _disk,
    as_user,
    baseline,
    helpers_state,
    world,
)

CHAT = {
    "chat.jsonl": json.dumps({"user": "newer", "assistant": "b"}) + "\n",
    "chat.jsonl.1": json.dumps({"user": "older", "assistant": "a"}) + "\n",
}


def _folder(world, name):
    with world["session_local"]() as db:
        row = db.query(Project).filter_by(name=name).one()
        return project_registry.project_dir(row)


@pytest.mark.parametrize(
    ("who", "owner_holds_the_lock"),
    [("viewer", False), ("viewer", True), ("editor", True), ("owner", False)],
)
def test_duplicating_leaves_every_source_file_unchanged(
    world, client, as_user, who, owner_holds_the_lock
):
    source = world["path"]
    for name, text in CHAT.items():
        (source / name).write_text(text, encoding="utf-8")
    (source / "uploads" / "u1").mkdir(parents=True)
    (source / "uploads" / "u1" / "note.txt").write_text("reference")
    if owner_holds_the_lock:
        locked = client.post(f"/api/projects/{world['project']}/lock")
        assert locked.status_code == 200, locked.text
    before = _disk(source)

    http = client if who == "owner" else as_user(world[who])
    loaded = http.get(f"/api/projects/{world['project']}")
    assert loaded.status_code == 200, loaded.text
    saved = http.post(f"/api/projects/{who}_copy", params={"rebind": True})
    assert saved.status_code == 200, saved.text

    assert _disk(source) == before
    copy = _folder(world, f"{who}_copy")
    assert copy != source
    # The copy carries the conversation too (owner decision CHAT-COPY-1).
    for name, text in CHAT.items():
        assert (copy / name).read_text(encoding="utf-8") == text
    assert (copy / "uploads" / "u1" / "note.txt").read_text() == "reference"


def test_after_a_duplicate_the_next_turn_is_written_to_the_copy(world, client):
    from services import chat_service
    from services.pypsa_service import PyPSAService

    source = world["path"]
    (source / "chat.jsonl").write_text(CHAT["chat.jsonl"], encoding="utf-8")
    assert client.get(f"/api/projects/{world['project']}").status_code == 200
    ctx = world["ctx"]
    chat_service.get_persist_path(ctx)  # cached for the source
    saved = client.post("/api/projects/next_turn_copy", params={"rebind": True})
    assert saved.status_code == 200, saved.text

    copy = _folder(world, "next_turn_copy")
    bound = [
        c
        for c in PyPSAService._contexts.values()
        if c.loaded_project == "next_turn_copy"
    ]
    assert bound
    assert chat_service.get_persist_path(bound[0]) == copy / "chat.jsonl"


@pytest.mark.parametrize("rebind", [True, False])
@pytest.mark.parametrize("source_chat", [[], ["chat.jsonl"], list(CHAT)])
def test_overwriting_a_project_leaves_none_of_its_chat(
    world, client, rebind, source_chat
):
    for name in source_chat:
        (world["path"] / name).write_text(CHAT[name], encoding="utf-8")
    target = _overwritten(client, world)

    saved = client.post(
        "/api/projects/overwritten", params={"rebind": rebind, "force": True}
    )
    assert saved.status_code == 200, saved.text
    left = {n: (target / n).read_text() for n in CHAT if (target / n).exists()}
    assert left == {n: CHAT[n] for n in source_chat}


@pytest.mark.parametrize("bound", [True, False])
@pytest.mark.parametrize("source_chat", [[], list(CHAT)])
def test_an_unconfirmed_overwrite_keeps_the_targets_chat(
    world, client, bound, source_chat
):
    """`rebind` alone: the app showed no overwrite warning (CHAT-COPY-1)."""
    for name in source_chat:
        (world["path"] / name).write_text(CHAT[name], encoding="utf-8")
    target = _overwritten(client, world)
    if not bound:
        assert client.post("/api/network/reset").status_code == 200
        bus = client.post("/api/network/buses", json={"name": "B1"})
        assert bus.status_code in (200, 201), bus.text
    saved = client.post("/api/projects/overwritten", params={"rebind": True})
    assert saved.status_code == 200, saved.text
    assert {n: (target / n).read_text() for n in CHAT} == dict.fromkeys(CHAT, OLD)


OLD = "the overwritten project's own chat\n"


def _overwritten(client, world):
    first = client.post("/api/projects/overwritten", params={"rebind": False})
    assert first.status_code == 200, first.text
    target = _folder(world, "overwritten")
    for name in CHAT:
        (target / name).write_text(OLD)
    return target


def test_overwrite_and_create_starts_without_the_old_chat(world, client):
    """The New project dialog resets the network, then saves with force."""
    target = _overwritten(client, world)
    assert client.post("/api/network/reset").status_code == 200
    saved = client.post("/api/projects/overwritten", params={"force": True})
    assert saved.status_code == 200, saved.text
    assert not [n for n in CHAT if (target / n).exists()]


@pytest.mark.parametrize(
    "params", [{}, {"rebind": True}, {"force": True, "expect": True}]
)
def test_saving_the_open_project_keeps_its_chat(world, client, params):
    """Also when a reset, as a network import does, left the session unbound."""
    source, name = world["path"], source_name(world)
    for file, text in CHAT.items():
        (source / file).write_text(text, encoding="utf-8")
    if "expect" in params:
        params = {**params, "expect": name}
    url = f"/api/projects/{name}"
    assert client.get(url).status_code == 200
    # Still bound, forced without `expect`: closing a project tab saves so.
    assert client.post(url, params={"force": True}).status_code == 200
    assert client.post("/api/network/reset").status_code == 200
    bus = client.post("/api/network/buses", json={"name": "B1"})
    assert bus.status_code in (200, 201), bus.text
    saved = client.post(url, params=params)
    assert saved.status_code == 200, saved.text
    for file, text in CHAT.items():
        assert (source / file).read_text(encoding="utf-8") == text


@pytest.mark.parametrize("params", [{}, {"rebind": True}])
def test_saving_an_imported_network_under_its_own_name_keeps_the_chat(
    world, client, params
):
    """A file import unbinds the session, and Save then asks for a name."""
    source, name = world["path"], source_name(world)
    for file, text in CHAT.items():
        (source / file).write_text(text, encoding="utf-8")
    assert client.get(f"/api/projects/{name}").status_code == 200
    exported = (source / "network.nc").read_bytes()
    imported = client.post(
        "/api/io/import/netcdf", files={"file": ("edited.nc", exported)}
    )
    assert imported.status_code == 200, imported.text
    assert client.get("/api/network/meta").json()["loaded_project"] is None
    saved = client.post(f"/api/projects/{name}", params=params)
    assert saved.status_code == 200, saved.text
    for file, text in CHAT.items():
        assert (source / file).read_text(encoding="utf-8") == text


def source_name(world):
    with world["session_local"]() as db:
        return db.get(Project, uuid.UUID(str(world["project"]))).name


@pytest.mark.parametrize("failing", list(CHAT))
def test_a_failed_copy_never_leaves_the_overwritten_chat(
    world, client, monkeypatch, failing
):
    source = world["path"]
    for name, text in CHAT.items():
        (source / name).write_text(text, encoding="utf-8")
    target = _overwritten(client, world)
    real = shutil.copy2

    def flaky(src, dst, *args, **kwargs):
        if Path(src).name == failing:
            Path(dst).write_text("cut o")
            raise OSError("disk full")
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", flaky)
    saved = client.post(
        "/api/projects/overwritten", params={"rebind": True, "force": True}
    )
    assert saved.status_code == 200, saved.text
    assert not (target / failing).exists()
    for name in set(CHAT) - {failing}:
        assert not (target / name).exists() or (target / name).read_text() == CHAT[name]
    assert {n: (source / n).read_text() for n in CHAT} == CHAT


@pytest.mark.parametrize("replace", [True, False])
def test_a_lineage_step_onto_the_same_folder_keeps_the_chat(tmp_path, replace):
    from services import chat_service
    from services.project_context import ProjectContext

    (tmp_path / "chat.jsonl").write_text(CHAT["chat.jsonl"], encoding="utf-8")
    chat_service.handle_save_lineage(
        ProjectContext(network=None, loaded_project="A"),
        "B",
        chat_service.SAVE_LINEAGE_REBIND,
        source_name="A",
        source_dir=tmp_path,
        target_dir=tmp_path,
        replace=replace,
    )
    text = (tmp_path / "chat.jsonl").read_text(encoding="utf-8")
    assert text == CHAT["chat.jsonl"]


@pytest.mark.parametrize("kept", list(CHAT))
def test_a_target_with_one_chat_file_is_not_mixed_with_the_source(world, client, kept):
    for name, text in CHAT.items():
        (world["path"] / name).write_text(text, encoding="utf-8")
    target = _overwritten(client, world)
    for name in set(CHAT) - {kept}:
        (target / name).unlink()
    saved = client.post("/api/projects/overwritten", params={"rebind": True})
    assert saved.status_code == 200, saved.text
    left = {n: (target / n).read_text() for n in CHAT if (target / n).exists()}
    assert left == {kept: OLD}


@pytest.fixture
def assistant(world, client):
    """The assistant's tools, acting as the project's owner."""
    from services import chat_tools

    previous = chat_tools.acting_user_id()
    chat_tools.set_acting_user(client.get("/api/auth/me").json()["id"])
    yield chat_tools
    chat_tools.set_acting_user(previous)


@pytest.mark.parametrize("force", [True, False])
def test_the_assistants_save_after_an_import_drops_a_chat_only_with_force(
    world, client, assistant, force
):
    target = _overwritten(client, world)
    assert client.post("/api/network/reset").status_code == 200
    bus = client.post("/api/network/buses", json={"name": "B1"})
    assert bus.status_code in (200, 201), bus.text
    assistant.save_project("overwritten", force=force)
    left = {n: (target / n).read_text() for n in CHAT if (target / n).exists()}
    assert left == ({} if force else dict.fromkeys(CHAT, OLD))


@pytest.mark.parametrize(
    ("closed", "ran"), [("before", True), ("while it waits", False), (None, True)]
)
def test_a_forced_save_card_names_the_project_the_server_has_open(
    world, client, assistant, closed, ran
):
    """Another tab can close the project, which this tab does not show."""
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession

    source, name = world["path"], source_name(world)
    for file, text in CHAT.items():
        (source / file).write_text(text, encoding="utf-8")
    assert client.get(f"/api/projects/{name}").status_code == 200

    def close():
        assert client.post("/api/network/reset").status_code == 200
        bus = client.post("/api/network/buses", json={"name": "B1"})
        assert bus.status_code in (200, 201), bus.text

    if closed == "before":
        close()
    session, frames = ChatSession(), []
    call = {"id": "s1", "name": "save_project", "input": {"name": name, "force": True}}
    for event, data in dispatch_tool_call(session, call, [], guided=False):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            assert data["open_project"] == (None if closed == "before" else name)
            if closed == "while it waits":
                close()
            session.record_decision(data["confirmation_token"], "approve")
    kinds = [d["error_kind"] for e, d in frames if e == "tool_error"]
    assert kinds == ([] if ran else ["confirmation_revoked"]), frames
    kept = all((source / f).exists() for f in CHAT)
    assert kept == (closed != "before")


@pytest.mark.parametrize(
    ("tool", "decision", "refusals"),
    [
        ("save_project", "approve", ["confirmation_revoked"]),
        ("save_project", "deny", ["confirmation_denied"]),
        ("delete_component", "approve", []),
    ],
)
def test_a_rename_while_the_card_waits_revokes_only_an_approved_save(
    world, client, assistant, tool, decision, refusals
):
    """A rename leaves the saved rules alone, so only the open project's name
    tells that the save's card no longer holds."""
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession

    name = source_name(world)
    assert client.get(f"/api/projects/{name}").status_code == 200
    assert "B1" in [b["name"] for b in client.get("/api/network/buses").json()]
    args = {
        "save_project": {"name": name, "force": True},
        "delete_component": {"component_class": "Bus", "name": "B1"},
    }[tool]
    session, frames, cards = ChatSession(), [], 0
    call = {"id": "s1", "name": tool, "input": args}
    for event, data in dispatch_tool_call(session, call, [], guided=False):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            cards += 1
            renamed = client.post(
                f"/api/projects/{name}/rename", json={"new_name": "renamed"}
            )
            assert renamed.status_code == 200, renamed.text
            session.record_decision(data["confirmation_token"], decision)
    assert cards == 1
    assert [d["error_kind"] for e, d in frames if e == "tool_error"] == refusals, frames
    with world["session_local"]() as db:
        assert db.query(Project).filter_by(name=name).count() == 0
    if tool == "delete_component":
        assert "B1" not in [b["name"] for b in client.get("/api/network/buses").json()]


def test_the_assistant_is_told_that_force_replaces_the_chat():
    from harness.catalogue import TOOLS

    tool = next(t for t in TOOLS if t["name"] == "save_project")
    assert "replaces that project's chat history" in tool["description"]


@pytest.mark.parametrize("how", ["bundle", "template"])
def test_a_bundle_or_template_never_lands_on_an_existing_project(world, client, how):
    """Both only create: a taken name is refused and its folder is untouched."""
    bundle = client.get(f"/api/projects/{source_name(world)}/bundle")
    assert bundle.status_code == 200, bundle.text
    target = _overwritten(client, world)
    before = _disk(target)
    if how == "bundle":
        made = client.post(
            "/api/projects/import_bundle",
            params={"name": "overwritten"},
            files={"file": ("p.pypsaproj.zip", bundle.content)},
        )
    else:
        made = client.post(
            "/api/projects/from_template/eh_microgrid", params={"name": "overwritten"}
        )
    assert made.status_code == 409, made.text
    assert _disk(target) == before
