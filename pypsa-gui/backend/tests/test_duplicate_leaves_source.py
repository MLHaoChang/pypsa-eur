# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa: F811 - pytest fixtures are imported, then named as parameters
"""Duplicating a project never changes the source.

The wizard's Duplicate is `load(source)` then `save(copy, rebind=true)`. That
save used to MOVE `chat.jsonl` out of the source, so anyone who could open a
shared project, a viewer included, took its chat history away from everyone.
"""

import json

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
    first = client.post("/api/projects/overwritten", params={"rebind": False})
    assert first.status_code == 200, first.text
    target = _folder(world, "overwritten")
    for name in CHAT:
        (target / name).write_text("the overwritten project's own chat\n")

    saved = client.post(
        "/api/projects/overwritten", params={"rebind": rebind, "force": True}
    )
    assert saved.status_code == 200, saved.text
    left = {n: (target / n).read_text() for n in CHAT if (target / n).exists()}
    assert left == {n: CHAT[n] for n in source_chat}
