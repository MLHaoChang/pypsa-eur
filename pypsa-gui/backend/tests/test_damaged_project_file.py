"""An old project whose metadata.json cannot be read comes in (import, claim); the app then lists, opens and
saves it beside the others (second pass on #3436: it stopped the whole list)."""

from __future__ import annotations

import shutil
import uuid

import pytest
from services import legacy_import, legacy_migrate

DAMAGED = {
    "nested": "[" * 200_000 + "]" * 200_000,
    "nested inside": '{"settings": ' + "[" * 200_000 + "]" * 200_000 + "}",
    "huge number": '{"network_revision": ' + "1" * 5_000 + "}",
    "no object": "[1]",
    "scenario type a list": '{"scenario_type": ["base"], "scenario_description": {"a": 1}}',
    "scenario text a list": '{"scenario_description": ["base"]}',
}


@pytest.fixture
def old(client, tmp_path, project_storage_dir):
    """A root with one old project "Old", its network one the app wrote, and a sound project "Sound" in the app."""
    assert client.post("/api/projects/Sound").status_code == 200
    (tmp_path / "old" / "Old").mkdir(parents=True)
    shutil.copy(
        project_storage_dir("Sound") / "network.nc",
        tmp_path / "old" / "Old" / "network.nc",
    )
    return tmp_path / "old"


@pytest.mark.parametrize("text", DAMAGED.values(), ids=DAMAGED.keys())
@pytest.mark.parametrize("way", ["import", "claim"])
def test_a_project_brought_in_with_a_damaged_file_is_listed_opened_and_saved(
    client, old, _auth_db, seeded_identity, monkeypatch, way, text
):
    (old / "Old" / "metadata.json").write_text(text, encoding="utf-8")
    org, user = (uuid.UUID(str(seeded_identity[k])) for k in ("org_id", "user_id"))
    with _auth_db[1]() as db:
        if way == "import":
            legacy_import.import_all(db, old, org, user, apply=True)
        else:
            monkeypatch.setattr(legacy_migrate, "_legacy_root", lambda: old)
            legacy_migrate.claim_legacy_project(db, "Old", org, user, [])
        db.commit()

    def ids():
        listed = client.get("/api/projects/")
        assert listed.status_code == 200, listed.text
        return {row["name"]: row["id"] for row in listed.json()}

    assert ids().keys() >= {"Sound", "Old"}
    steps = (  # read it, open it, its flow, save it
        (client.get, "Old"),
        (client.post, f"{ids()['Old']}/activate"),
        (client.get, "Old/flow"),
        (client.post, "Old"),
    )
    for act, path in steps:
        done = act(f"/api/projects/{path}")
        assert done.status_code == 200, (path, done.text)
    assert ids().keys() >= {"Sound", "Old"}


@pytest.mark.parametrize("text", DAMAGED.values(), ids=DAMAGED.keys())
def test_every_reader_of_a_damaged_file_gives_its_answer_for_none(tmp_path, text):
    from services import (
        flow_scope,
        load_reactive,
        project_settings,
        template_display_names,
    )

    readers = (
        project_settings.read_settings,
        flow_scope._recorded_grid_template,
        template_display_names.recorded_template_id,
        load_reactive._imported,
    )
    without = [read(tmp_path) for read in readers]
    (tmp_path / "metadata.json").write_text(text, encoding="utf-8")
    assert [read(tmp_path) for read in readers] == without


@pytest.mark.parametrize(
    "text", [DAMAGED["nested"], DAMAGED["huge number"]], ids=["nested", "huge number"]
)
def test_the_chats_settings_card_asks_for_a_save_instead_of_failing(
    client, monkeypatch, project_storage_dir, text
):
    from harness import edit_card

    assert client.post("/api/projects/Card").status_code == 200
    (project_storage_dir("Card") / "metadata.json").write_text(text, encoding="utf-8")
    monkeypatch.setattr(edit_card, "_project_name", lambda args: "Card")
    with pytest.raises(Exception, match="Save 'Card' before changing its settings"):
        edit_card._stored_project_settings({})
