"""
SC-07 V rows left partial in sc-07/record.md, scene half (issue 08).

Each test names the V row whose missing half it proves, on the `assoc` project
(a multi-energy network with a process Link `haber` B1→nh3, a Store `nh3_tank`
on nh3 and a StorageUnit `bess`), through the chat tools the harness dispatches.
No provider calls.
"""

from __future__ import annotations

import pathlib
import time

import pytest
from fastapi import HTTPException

from harness import catalogue, edit_card
from services import chat_tools
from services.pypsa_service import PyPSAService
from services.site_scene import proposals
from tests.test_sc07_bindings import (
    IT,
    PLACE,
    _model_state,
    _scope,
    args_of,
    bind,
    refused,
    revision,
)
from tests import test_sc07_bindings as _bindings
from tests import test_chat_access as _access
from tests.test_site_scene_associations import A, NAME, _get

# Fixtures shared with their home module (assigned, not imported, so the
# test parameters that name them do not shadow an import).
site = _bindings.site
peer = _access.peer


def _counts():
    n = PyPSAService.get_network()
    return {
        c: len(getattr(n, c))
        for c in ("buses", "loads", "links", "stores", "storage_units", "generators")
    }


def _previews():
    return sorted(
        (k[1], e["owner"], e["status"]) for k, e in proposals._entries.items()
    )


def _untouched(client):
    """G3: the model, its component counts, the scene revision and the previews."""
    return _model_state(), _counts(), revision(client), _previews()


# ── V95: native connection versus scene link ────────────────────────────────


def test_v95_an_output_to_storage_request_reads_the_native_ports_and_maps_without_a_model_change(
    client, site
):
    # The native ports are read, not inferred: haber's output bus is the tank's bus.
    haber = chat_tools.get_component("Link", "haber")
    tank = chat_tools.get_component("Store", "nh3_tank")
    assert (haber["bus0"], haber["bus1"]) == ("B1", "nh3") and tank["bus"] == "nh3"
    # The existing topology is shown on the Site (a scene mapping), never rewired.
    before, counts = _model_state(), _counts()
    prep = bind(
        client,
        {"feature": A, "target": {"class": "Link", "name": "haber"}},
        {"feature": A, "target": {"class": "Store", "name": "nh3_tank"}},
    )
    assert prep["status"] == "ready" and prep["summary"]["model_changes"] == "none"
    # The preview says a model change (a new connection) would be its own card.
    assert "its own card" in prep["note"]
    rev = revision(client)
    chat_tools.site_scene_apply(**args_of(prep))
    assert revision(client) == rev + 1
    assert _model_state() == before and _counts() == counts
    n = PyPSAService.get_network()
    assert (n.links.at["haber", "bus1"], n.stores.at["nh3_tank", "bus"]) == (
        "nh3",
        "nh3",
    )


@pytest.mark.parametrize(
    "target, code",
    [
        ({"class": "Store", "name": "h2_tank"}, "unknown_target"),  # missing endpoint
        (
            {"class": "Link", "name": "cable"},
            "unsupported_target",
        ),  # not a process port
        (
            {"class": "Bus", "name": "nh3"},
            "unsupported_target",
        ),  # a bus is not attachable
    ],
)
def test_v95_a_missing_or_incompatible_endpoint_is_refused_with_no_card(
    client, site, target, code
):
    before = _untouched(client)
    out = bind(client, {"feature": A, "target": target})
    assert out["status"] == "unresolved" and out["code"] == code
    assert "apply_with" not in out and not proposals.has_ready(*_scope())
    assert _untouched(client) == before


def test_v95_a_new_native_connection_is_its_own_model_card_never_the_scene_card():
    # A new Link is the native create tool's write: its own card, its own route.
    assert catalogue.safety_tier_for("create_component") == "write"
    assert ("POST", "/api/network/links") in catalogue.TOOL_ROUTES["create_component"]
    # The scene tools reach only the scene routes, so a scene card cannot add a Link.
    for name in ("site_scene_prepare", "site_scene_apply"):
        assert all("/scene/" in path for _m, path in catalogue.TOOL_ROUTES[name])
    card = edit_card.preview(
        "create_component",
        {
            "component_class": "Link",
            "name": "nh3_fill",
            "attrs": {"bus0": "nh3", "bus1": "B1", "p_nom": 1.0},
        },
    )
    assert card is not None and "nh3_fill" in repr(card)


# ── V64: expiry and revoked access refuse Apply ─────────────────────────────


class _Clock:
    """`proposals`' own time source, moved by the test (never a sleep)."""

    def __init__(self, now):
        self.now = now

    def monotonic(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


def _created(prep):
    key, _owner = _scope()
    return proposals._entries[(key, prep["proposal_id"])]["created"]


def _foreground(project, monkeypatch, uuid):
    """The project's resident context as this thread's, as the `site` fixture sets it."""
    key = next(
        k
        for k, c in PyPSAService._contexts.items()
        if c.storage_dir
        and pathlib.Path(c.storage_dir).resolve() == pathlib.Path(project).resolve()
    )
    ctx = PyPSAService.set_active(key)
    monkeypatch.setattr(ctx, "project_uuid", uuid, raising=False)
    monkeypatch.setattr(
        ctx, "loaded_project", ctx.loaded_project or NAME, raising=False
    )


@pytest.mark.parametrize("late, applies", [(-1, True), (1, False)])
def test_v64_a_preview_applies_until_its_ttl_and_is_expired_after(
    client, site, monkeypatch, late, applies
):
    prep = bind(client, IT)
    monkeypatch.setattr(
        proposals, "time", _Clock(_created(prep) + proposals.TTL_SECONDS + late)
    )
    if applies:
        out = chat_tools.site_scene_apply(**args_of(prep))
        assert out["read_back"]["receipt_found"] is True
        return
    model, counts, rev, previews = _untouched(client)
    refused("proposal_expired", chat_tools.site_scene_apply, **args_of(prep))
    after = _untouched(client)
    # Expiry only removes previews: none is added, applied or relabelled.
    assert after[:3] == (model, counts, rev) and set(after[3]) <= set(previews)
    assert prep["proposal_id"] not in {pid for pid, _o, _s in after[3]}


def test_v64_apply_after_the_membership_is_removed_is_not_found_and_writes_nothing(
    client, site, peer, project_row, monkeypatch
):
    browser, peer_id = peer
    members = f"/api/projects/{NAME}/members"
    assert client.put(members, json={"user_ids": [peer_id]}).status_code == 200
    pid = project_row(NAME).id
    # The member takes the project's edit lock, as their browser would.
    assert client.delete(f"/api/projects/{pid}/lock").status_code == 200
    assert browser.post(f"/api/projects/{pid}/activate").status_code == 200
    assert browser.post(f"/api/projects/{pid}/lock").status_code == 200
    _foreground(site, monkeypatch, str(pid))
    chat_tools.set_acting_user(peer_id)
    prep = bind(client, IT)  # the member's own preview
    assert prep["status"] == "ready"
    # The owner takes the lock back and removes the member.
    assert browser.delete(f"/api/projects/{pid}/lock").status_code == 200
    assert client.post(f"/api/projects/{pid}/lock").status_code == 200
    assert client.put(members, json={"user_ids": []}).status_code == 200
    before = _untouched(client)
    with pytest.raises(HTTPException) as exc:
        chat_tools.site_scene_apply(**args_of(prep))
    assert exc.value.status_code == 404
    assert _untouched(client) == before


# ── V68: a missing load asks ────────────────────────────────────────────────


def test_v68_a_missing_load_is_asked_about_never_invented(client, site):
    counts = _counts()
    out = bind(client, {"feature": A, "target": {"class": "Load", "name": "chiller"}})
    assert out["status"] == "unresolved" and out["code"] == "unknown_target"
    assert out["question"] and "apply_with" not in out
    assert _counts() == counts


# ── V92: battery adjustment is scene-only ───────────────────────────────────


def test_v92_moving_the_existing_battery_changes_the_scene_only_and_reads_back(
    client, site
):
    chat_tools.site_scene_apply(
        **args_of(
            chat_tools.site_scene_prepare(
                "campus", "place_existing", revision(client), PLACE
            )
        )
    )
    n = PyPSAService.get_network()
    rating = (
        n.storage_units.at["bess", "p_nom"],
        n.storage_units.at["bess", "max_hours"],
    )
    before, counts = _model_state(), _counts()
    moved = {"placements": {"StorageUnit:bess": {"x": 70.0, "y": -40.0, "heading": 90}}}
    prep = chat_tools.site_scene_prepare(
        "campus", "place_existing", revision(client), moved
    )
    assert prep["summary"]["model_changes"] == "none"
    rev = revision(client)
    out = chat_tools.site_scene_apply(**args_of(prep))
    assert out["read_back"]["receipt_found"] is True
    assert out["receipt"]["revision"] == revision(client) == rev + 1
    placed = _get(client)["site"]["placements"]["StorageUnit:bess"]
    assert (placed["x"], placed["y"], placed["heading"]) == (70.0, -40.0, 90)
    n = PyPSAService.get_network()
    assert (
        n.storage_units.at["bess", "p_nom"],
        n.storage_units.at["bess", "max_hours"],
    ) == rating
    assert _model_state() == before and _counts() == counts


# ── V93: no duplicate Load ──────────────────────────────────────────────────


def test_v93_mapping_a_load_twice_creates_no_second_load(client, site):
    before = _untouched(client)
    detail = refused("invalid_input", bind, client, IT, IT)
    assert detail.get("code") == "duplicate"
    assert _untouched(client) == before
    model, counts = before[:2]
    chat_tools.site_scene_apply(**args_of(bind(client, IT)))
    # A bind is the whole new set: mapping `it` again replaces its mapping, never adds one.
    chat_tools.site_scene_apply(**args_of(bind(client, IT)))
    mapped = [a for a in _get(client)["associations"] if a["name"] == "it"]
    assert len(mapped) == 1 and mapped[0]["feature"] == A
    assert (_model_state(), _counts()) == (model, counts)


# ── V94: existing assets only, exact names ──────────────────────────────────


@pytest.mark.parametrize(
    "key", ["StorageUnit:bes", "StorageUnit:BESS", "Generator:pv2"]
)
def test_v94_a_similar_or_missing_asset_is_not_placed_or_created(client, site, key):
    before = _untouched(client)
    placement = {"placements": {key: {"x": 60.0, "y": -50.0, "heading": 0}}}
    try:
        out = chat_tools.site_scene_prepare(
            "campus", "place_existing", revision(client), placement
        )
    except HTTPException as exc:
        assert exc.value.detail["error_kind"] == "invalid_input", exc.value.detail
    else:
        assert out["status"] in ("unresolved", "clarify") and "apply_with" not in out
    assert not proposals.has_ready(*_scope())
    assert _untouched(client) == before
    assert "StorageUnit:bess" not in _get(client)["site"]["placements"]


# ── V96: a scene change cannot edit a native capacity ───────────────────────


def test_v96_capacity_is_native_schema_with_its_unit_and_a_scene_apply_leaves_it(
    client, site
):
    schema = chat_tools.get_component_schema("StorageUnit", query="p_nom")
    field = next(f for f in schema["items"] if f["name"] == "p_nom")
    assert field["native_unit"] == "MW" and field["editable"] is True
    p_nom = PyPSAService.get_network().storage_units.at["bess", "p_nom"]
    model, counts = _model_state(), _counts()
    for action in ("place_existing", "bind_targets"):
        prep = (
            chat_tools.site_scene_prepare(
                "campus", "place_existing", revision(client), PLACE
            )
            if action == "place_existing"
            else bind(
                client,
                {"feature": A, "target": {"class": "StorageUnit", "name": "bess"}},
            )
        )
        rev = revision(client)
        chat_tools.site_scene_apply(**args_of(prep))
        assert (
            revision(client) == rev + 1
        )  # the scene moves by one; the model not at all
    assert PyPSAService.get_network().storage_units.at["bess", "p_nom"] == p_nom
    assert (_model_state(), _counts()) == (model, counts)


# ── V98: an unsupported scene request is pointed at its native place ────────


def test_v98_an_action_chat_does_not_serve_makes_no_preview_and_writes_nothing(
    client, site
):
    # Holds under any allowed fix of issue 12 (a refusal, or a pointer to Site 3D):
    # no preview, no card, nothing written.
    before = _untouched(client)
    try:
        out = chat_tools.site_scene_prepare(
            "campus", "generate_blender", revision(client), {}
        )
    except HTTPException as exc:
        assert exc.status_code < 500, exc.detail
    else:
        assert "apply_with" not in out and "proposal_id" not in out
    assert not proposals.has_ready(*_scope())
    assert _untouched(client) == before


@pytest.mark.parametrize(
    "goal, entry",
    [
        ("Make a .blend of the campus", "site_scene_blender_worker"),
        ("Export the campus scene for Blender as a glb", "site_scene_export"),
    ],
)
def test_v98_an_unsupported_scene_tool_names_its_native_editor(client, goal, entry):
    from harness.session import ChatSession
    from services.not_via_chat import NOT_VIA_CHAT

    chat_tools.set_chat_session(ChatSession())
    hits = chat_tools.find_capabilities(goal)["not_via_chat"]
    expected = next(e for e in NOT_VIA_CHAT if e["id"] == entry)
    assert hits and hits[0]["title"] == expected["title"]
    assert hits[0]["page"] == "Site 3D"


@pytest.mark.parametrize(
    "action, entry",
    [
        ("generate_blender", "site_scene_blender_worker"),
        ("blender_return", "site_scene_blender_worker"),
        ("export", "site_scene_export"),
    ],
)
def test_v98_an_unserved_action_refusal_points_at_site_3d(client, site, action, entry):
    from services.not_via_chat import NOT_VIA_CHAT

    expected = next(e for e in NOT_VIA_CHAT if e["id"] == entry)
    with pytest.raises(HTTPException) as exc:
        chat_tools.site_scene_prepare("campus", action, revision(client), {})
    detail = exc.value.detail
    assert detail["error_kind"] == "invalid_input"
    assert detail["not_via_chat"] == entry
    assert (detail["page"], detail["panel"]) == (expected["page"], expected["panel"])
    assert "Site 3D" in detail["message"] or "Site canvas" in detail["message"]
    assert "/api/" not in detail["message"]


def test_v98_an_unmapped_action_keeps_the_bare_refusal(client, site):
    with pytest.raises(HTTPException) as exc:
        chat_tools.site_scene_prepare("campus", "no_such_action", revision(client), {})
    assert "not_via_chat" not in exc.value.detail


@pytest.mark.parametrize("action", [["export"], {"a": 1}])
def test_v98_a_non_string_action_still_gets_invalid_input_without_a_pointer(
    client, site, action
):
    with pytest.raises(HTTPException) as exc:
        chat_tools.site_scene_prepare("campus", action, revision(client), {})
    assert exc.value.detail["error_kind"] == "invalid_input"
    assert "not_via_chat" not in exc.value.detail
