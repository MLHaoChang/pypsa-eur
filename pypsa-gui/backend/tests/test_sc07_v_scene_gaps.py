"""
SC-07 V rows left partial in sc-07/record.md, scene half (issue 08).

Each test names the V row whose missing half it proves, on the `assoc` project
(a multi-energy network with a process Link `haber` B1→nh3, a Store `nh3_tank`
on nh3 and a StorageUnit `bess`), through the chat tools the harness dispatches.
No provider calls.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from harness import catalogue, edit_card
from services import chat_tools
from services.pypsa_service import PyPSAService
from services.site_scene import chat, proposals, store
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
from tests.test_site_scene_associations import A, _get

# Fixtures shared with their home module (assigned, not imported, so the
# test parameters that name them do not shadow an import).
site = _bindings.site


def _counts():
    n = PyPSAService.get_network()
    return {
        c: len(getattr(n, c))
        for c in ("buses", "loads", "links", "stores", "storage_units", "generators")
    }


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
    chat_tools.site_scene_apply(**args_of(prep))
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
    before = _model_state()
    out = bind(client, {"feature": A, "target": target})
    assert out["status"] == "unresolved" and out["code"] == code
    assert "apply_with" not in out and not proposals.has_ready(*_scope())
    assert _model_state() == before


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


def test_v64_an_expired_preview_refuses_apply_and_writes_nothing(
    client, site, monkeypatch
):
    prep = bind(client, IT)
    rev = revision(client)
    monkeypatch.setattr(proposals, "TTL_SECONDS", -1)
    refused("proposal_expired", chat_tools.site_scene_apply, **args_of(prep))
    assert revision(client) == rev and _get(client)["associations"] == []


def test_v64_apply_after_access_is_gone_is_not_found_and_writes_nothing(
    client, site, second_identity
):
    prep = bind(client, IT)
    rev = store.read_scene(site, "campus")["revision"]
    chat_tools.set_acting_user(second_identity["user_id"])
    with pytest.raises(HTTPException) as exc:
        chat_tools.site_scene_apply(**args_of(prep))
    assert exc.value.status_code == 404
    assert store.read_scene(site, "campus")["revision"] == rev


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
    out = chat_tools.site_scene_apply(**args_of(prep))
    assert out["read_back"]["receipt_found"] is True
    assert out["receipt"]["revision"] == revision(client)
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
    loads = len(PyPSAService.get_network().loads)
    detail = refused("invalid_input", bind, client, IT, IT)
    assert detail.get("code") == "duplicate"
    chat_tools.site_scene_apply(**args_of(bind(client, IT)))
    # A bind is the whole new set: mapping `it` again replaces its mapping, never adds one.
    chat_tools.site_scene_apply(**args_of(bind(client, IT)))
    mapped = [a for a in _get(client)["associations"] if a["name"] == "it"]
    assert len(mapped) == 1 and mapped[0]["feature"] == A
    assert len(PyPSAService.get_network().loads) == loads


# ── V94: existing assets only, exact names ──────────────────────────────────


@pytest.mark.parametrize(
    "key", ["StorageUnit:bes", "StorageUnit:BESS", "Generator:pv2"]
)
def test_v94_a_similar_or_missing_asset_is_not_placed_or_created(client, site, key):
    counts, before = _counts(), _model_state()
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
    assert _counts() == counts and _model_state() == before
    assert "StorageUnit:bess" not in _get(client)["site"]["placements"]


# ── V96: a scene change cannot edit a native capacity ───────────────────────


def test_v96_capacity_is_native_schema_with_its_unit_and_a_scene_apply_leaves_it(
    client, site
):
    schema = chat_tools.get_component_schema("StorageUnit", query="p_nom")
    field = next(f for f in schema["items"] if f["name"] == "p_nom")
    assert field["native_unit"] == "MW" and field["editable"] is True
    p_nom = PyPSAService.get_network().storage_units.at["bess", "p_nom"]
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
        chat_tools.site_scene_apply(**args_of(prep))
    assert PyPSAService.get_network().storage_units.at["bess", "p_nom"] == p_nom


# ── V98: an unsupported scene request is pointed at its native place ────────


def test_v98_an_action_chat_does_not_serve_is_refused_with_the_actions_it_does(
    client, site
):
    detail = refused(
        "invalid_input",
        chat_tools.site_scene_prepare,
        "campus",
        "generate_blender",
        revision(client),
        {},
    )
    assert detail.get("field") == "action"
    assert all(a in detail["message"] for a in chat.CHAT_ACTIONS)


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
