# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""LG-17a: an edit card binds the project it was shown for.

A card applied in another project refuses (`edit_preview_stale`), even with identical
rows, and nothing moves there; the same project still applies. The project is an opaque
`project` token on the card, an HMAC of (org_id, project uuid) under the server key, and
the digest covers it. Every apply path re-previews, so the token is recomputed from the
server's own context at apply time and never read from the client or a stored card.
"""

from __future__ import annotations

import copy
import hashlib
import types

import pytest
from fastapi import HTTPException

from harness import edit_card
from services import chat_tools
from services.asset_schema import provenance as P
from services.pypsa_service import PyPSAService
from tests.journey_wire import run_journey
from tests.test_oj05_selected_line_edit_journey import oj_grid  # noqa: F401
from tests.test_workflow_provider_parity import PROVIDERS
from tests.test_workflow_tools import helpers_state  # noqa: F401

PREVIEW, APPLY = (
    "/api/library_reference/preview",
    "/api/network/library_reference/apply",
)
GAS = {
    "component_class": "Generator",
    "name": "Gas",
    "technology": "onwind",
    "projection_year": 2030,
    "confirm": ["money_year"],
}
MESSAGE = "Apply the onwind reference to Gas."
OTHER = "lg17a-other"
ANOTHER = "shown for another project"


def _open_identical_other_project(client, install_network, name=OTHER):
    """A real second project whose Gas rows equal oj-grid's, opened as the live one."""
    from tests.oj_grid import build_oj_grid

    install_network(build_oj_grid(), name=name)
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text


def _reopen(client, name):
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text


def _inputs():
    n = PyPSAService.get_network()
    return n.generators.copy(deep=True), copy.deepcopy(P.get(n, "Generator", "Gas"))


def _unchanged(before):
    n = PyPSAService.get_network()
    assert n.generators.equals(before[0])
    assert P.get(n, "Generator", "Gas") == before[1]


def _stale(exc_info_or_response):
    detail = (
        exc_info_or_response.value.detail
        if hasattr(exc_info_or_response, "value")
        else exc_info_or_response.json()["detail"]
    )
    assert detail["error_kind"] == "edit_preview_stale"
    return detail


def _ctx(**kw):
    return types.SimpleNamespace(
        **{"org_id": None, "project_uuid": None, "loaded_project": None, **kw}
    )


@pytest.fixture
def active(monkeypatch):
    """Point the active context at a stand-in, for identity-only checks."""

    def _set(ctx):
        monkeypatch.setattr(
            PyPSAService, "get_active_context", classmethod(lambda cls: ctx)
        )
        return ctx

    return _set


# ── The token: opaque, keyed, one identity per project (L1, L7, mutants c, f) ──


def test_the_token_is_a_keyed_hash_that_names_no_org_or_uuid(active):
    active(
        _ctx(org_id="org-7f3a", project_uuid="9c1e2d4b-uuid", loaded_project="Baseline")
    )
    token = edit_card._project_token()
    assert len(token) == 16 and int(token, 16) >= 0
    identity = "org-7f3a:9c1e2d4b-uuid"
    assert "org-7f3a" not in token and "9c1e2d4b" not in token
    assert token != hashlib.sha256(identity.encode()).hexdigest()[:16]
    assert token != identity[:16]


def test_one_identity_per_project_whichever_path_reaches_it(active):
    """L1(a): the route-authorised row and the active context give one token for one project."""
    active(_ctx(org_id="o1", project_uuid="u1"))
    via_active = edit_card._project_token()
    active(_ctx(org_id="o2", project_uuid="u2"))
    with edit_card.for_project(types.SimpleNamespace(org_id="o1", id="u1")):
        via_row = edit_card._project_token()
    assert via_row == via_active
    assert edit_card._project_token() != via_active  # outside the route, B is open


def test_the_identity_is_the_project_not_its_name(active):
    """Two orgs may both own a `Baseline`; their cards never match."""
    active(_ctx(org_id="o1", project_uuid="u1", loaded_project="Baseline"))
    first = edit_card._project_token()
    active(_ctx(org_id="o2", project_uuid="u2", loaded_project="Baseline"))
    assert edit_card._project_token() != first


def test_the_same_project_in_another_context_object_keeps_its_token(active):
    """L1(b, c): a second session's, or a reloaded, context for one project applies its cards."""
    active(_ctx(org_id="o1", project_uuid="u1"))
    first = edit_card._project_token()
    active(_ctx(org_id="o1", project_uuid="u1"))
    assert edit_card._project_token() == first


# ── Unbound contexts and failing reads (L4, L5) ──


def test_two_unbound_contexts_never_share_a_token(active):
    a = active(_ctx())
    first = edit_card._project_token()
    assert edit_card._project_token() == first  # stable for the same New Project
    active(_ctx())
    assert edit_card._project_token() != first
    active(a)
    assert edit_card._project_token() == first


def test_a_context_that_cannot_hold_an_identity_fails_closed(active):
    class Frozen:
        __slots__ = ("org_id", "project_uuid", "loaded_project")

        def __init__(self):
            self.org_id = self.project_uuid = self.loaded_project = None

    active(Frozen())
    assert edit_card._project_token() != edit_card._project_token()


def test_a_raising_identity_read_fails_closed(monkeypatch):
    def boom(cls):
        raise RuntimeError("no context")

    monkeypatch.setattr(PyPSAService, "get_active_context", classmethod(boom))
    assert edit_card._project_token() != edit_card._project_token()


def test_an_unreadable_server_key_refuses_and_never_falls_back(monkeypatch, active):
    from services import assurance_records

    active(_ctx(org_id="o1", project_uuid="u1"))

    def boom(domain):
        raise ValueError("assurance_key_invalid")

    monkeypatch.setattr(assurance_records, "server_key", boom)
    with pytest.raises(ValueError):
        edit_card._project_token()


# ── require_current through a stand-in adapter: every tool family shares this seam ──


@pytest.fixture
def probe(monkeypatch):
    """A registered edit whose rows never change, so only the project can move."""
    rows = [
        {
            "component_class": "Generator",
            "name": "Gas",
            "field": "p_nom",
            "label": "p_nom",
            "old": 1.0,
            "new": 2.0,
            "unit": "MW",
            "role": "typed",
        }
    ]
    state = {"rows": rows}
    adapter = edit_card.Adapter(
        "component", lambda args: copy.deepcopy(state["rows"]), lambda args, r: [2.0]
    )
    monkeypatch.setitem(edit_card.ADAPTERS, "lg17a_probe", adapter)
    return state


def test_a_card_from_another_project_refuses_with_the_project_wording(active, probe):
    active(_ctx(org_id="o1", project_uuid="u1"))
    card = edit_card.preview("lg17a_probe", {})
    edit_card.require_current("lg17a_probe", {}, card)  # same project: applies
    active(_ctx(org_id="o1", project_uuid="u2"))
    with pytest.raises(HTTPException) as exc:
        edit_card.require_current("lg17a_probe", {}, card)
    detail = _stale(exc)
    assert exc.value.status_code == 409 and ANOTHER in detail["message"]
    assert "o1" not in detail["message"] and "u2" not in detail["message"]


def test_a_value_change_in_the_same_project_keeps_todays_wording(active, probe):
    active(_ctx(org_id="o1", project_uuid="u1"))
    card = edit_card.preview("lg17a_probe", {})
    probe["rows"] = [{**probe["rows"][0], "old": 1.5}]
    with pytest.raises(HTTPException) as exc:
        edit_card.require_current("lg17a_probe", {}, card)
    detail = _stale(exc)
    assert ANOTHER not in detail["message"] and "values changed" in detail["message"]


def test_a_card_carrying_the_open_projects_token_still_refuses(active, probe):
    """The token is recomputed at apply time: a card claiming B's token does not apply A's digest in B."""
    active(_ctx(org_id="o1", project_uuid="u1"))
    card = edit_card.preview("lg17a_probe", {})
    active(_ctx(org_id="o1", project_uuid="u2"))
    forged = {**card, "project": edit_card._project_token()}
    with pytest.raises(HTTPException) as exc:
        edit_card.require_current("lg17a_probe", {}, forged)
    _stale(exc)


def test_new_project_saved_between_preview_and_apply_refuses_once(active, probe):
    """L5: the first save binds the context; its New Project card refuses once, as another project."""
    ctx = active(_ctx())
    card = edit_card.preview("lg17a_probe", {})
    ctx.org_id, ctx.project_uuid = "o1", "u1"
    with pytest.raises(HTTPException) as exc:
        edit_card.require_current("lg17a_probe", {}, card)
    assert ANOTHER in _stale(exc)["message"]
    edit_card.require_current("lg17a_probe", {}, edit_card.preview("lg17a_probe", {}))


def test_a_card_binds_the_project_its_adapter_reads_not_the_open_one(
    active, monkeypatch
):
    """A campus card names its project in `project_id`: it binds that row, wherever the user is,
    and applies there however the open project changes (lc06 d17)."""
    row_a = types.SimpleNamespace(org_id="o1", id="uA")
    reads = {"rows": [row_a]}

    def rows(args):
        for row in reads["rows"]:
            edit_card.shown_for(row)
        return [
            {
                "component_class": "Bus",
                "name": "b",
                "field": "x",
                "label": "x",
                "old": 1,
                "new": 2,
                "unit": "",
                "role": "typed",
            }
        ]

    monkeypatch.setitem(
        edit_card.ADAPTERS,
        "lg17a_campus",
        edit_card.Adapter("component", rows, lambda a, r: [2]),
    )
    active(_ctx(org_id="o1", project_uuid="uB"))
    card = edit_card.preview("lg17a_campus", {})
    with edit_card.for_project(row_a):
        assert card["project"] == edit_card._project_token()
    active(_ctx(org_id="o1", project_uuid="uC"))
    edit_card.require_current(
        "lg17a_campus", {}, card
    )  # the open project is not this card's input
    reads["rows"] = [types.SimpleNamespace(org_id="o1", id="uD")]
    with pytest.raises(HTTPException) as exc:
        edit_card.require_current("lg17a_campus", {}, card)
    assert ANOTHER in _stale(exc)["message"]
    reads["rows"] = [row_a, types.SimpleNamespace(org_id="o1", id="uD")]
    two = edit_card.preview("lg17a_campus", {})
    assert (
        two["project"] != edit_card.preview("lg17a_campus", {})["project"]
    )  # two projects: fails closed
    assert edit_card._READ.get() is None  # the record never outlives its preview


def test_a_campus_tool_card_binds_the_project_it_names(active, monkeypatch):
    """`edit_card_campus._with_project` records the row it resolved for `project_id`."""
    import contextlib

    from harness import edit_card_campus

    rows = {
        "Hub A": types.SimpleNamespace(org_id="o1", id="uA"),
        "Hub D": types.SimpleNamespace(org_id="o1", id="uD"),
    }

    @contextlib.contextmanager
    def acting():
        yield None, None

    monkeypatch.setattr(chat_tools, "_acting", acting)
    monkeypatch.setattr(
        chat_tools, "_gridspine_project", lambda db, user, name: rows[name]
    )

    def preview(args):
        return edit_card_campus._with_project(
            args,
            lambda project, db, user: [
                {
                    "component_class": "Bus",
                    "name": "b",
                    "field": "x",
                    "label": "x",
                    "old": 1,
                    "new": 2,
                    "unit": "",
                    "role": "typed",
                }
            ],
        )

    monkeypatch.setitem(
        edit_card.ADAPTERS,
        "lg17a_hub",
        edit_card.Adapter("component", preview, lambda a, r: [2]),
    )
    active(_ctx(org_id="o1", project_uuid="uB"))
    card = edit_card.preview("lg17a_hub", {"project_id": "Hub A"})
    with edit_card.for_project(rows["Hub A"]):
        assert card["project"] == edit_card._project_token()
    assert (
        card["project"]
        != edit_card.preview("lg17a_hub", {"project_id": "Hub D"})["project"]
    )


def test_the_card_carries_the_token_and_renders_it_as_no_row(active, probe):
    active(_ctx(org_id="o1", project_uuid="u1"))
    card = edit_card.preview("lg17a_probe", {})
    assert card["project"] == edit_card._project_token()
    assert all(
        "project" not in (row.get("field"), row.get("label")) for row in card["rows"]
    )
    without = {k: v for k, v in card.items() if k != "project"}
    assert edit_card._digest(without) != card["digest"]


# ── Real projects: the HTTP apply and the chat approval (LG-17-03) ──


def test_the_http_apply_refuses_a_card_from_another_project_and_moves_nothing(
    client,
    install_network,
    oj_grid,  # noqa: F811
):
    card = client.post(PREVIEW, json=GAS).json()["card"]
    _open_identical_other_project(client, install_network)
    assert client.post(PREVIEW, json=GAS).json()["card"]["rows"] == card["rows"]
    before = _inputs()
    r = client.post(APPLY, json={**GAS, "digest": card["digest"]})
    assert r.status_code == 409, r.text
    _stale(r)
    _unchanged(before)
    own = client.post(PREVIEW, json=GAS).json()["card"]
    r = client.post(APPLY, json={**GAS, "digest": own["digest"]})
    assert r.status_code == 200, r.text


def test_another_users_card_does_not_apply_where_this_user_works(
    client,
    install_network,
    oj_grid,  # noqa: F811
):
    """Security 4: X previews in A; Y, in B, posts X's digest. Identity is the server's open project."""
    x_card = client.post(PREVIEW, json=GAS).json()["card"]
    _open_identical_other_project(client, install_network)
    before = _inputs()
    r = client.post(APPLY, json={"digest": x_card["digest"], **GAS})
    assert r.status_code == 409
    _stale(r)
    _unchanged(before)


def test_the_same_project_reopened_still_applies_its_card(
    client,
    install_network,
    oj_grid,  # noqa: F811
):
    """L1(c): a rebind of the same project keeps the card."""
    card = client.post(PREVIEW, json=GAS).json()["card"]
    _reopen(client, PyPSAService.get_loaded_project())
    r = client.post(APPLY, json={**GAS, "digest": card["digest"]})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("layer", ["restrictions", "edit_card"])
def test_a_chat_card_approved_after_a_switch_refuses_and_moves_nothing(
    client,
    install_network,
    oj_grid,  # noqa: F811
    monkeypatch,
    layer,
):
    """The switch is refused twice over: the restriction snapshot (`confirmation_revoked`) and,
    with that layer stubbed out, the card's own project bind (`edit_preview_stale`)."""
    from harness import restrictions

    if layer == "edit_card":
        monkeypatch.setattr(
            restrictions, "require_current", lambda snapshot, session: None
        )
    first = PyPSAService.get_network()
    first_inputs = first.generators.copy(deep=True)
    moved = {}

    def on_frame(event, data):
        if event == "tool_pending_confirmation":
            _open_identical_other_project(client, install_network)
            moved["before"] = _inputs()
            chat_tools.chat_session().record_decision(
                data["confirmation_token"], "approve"
            )

    _, results, _, _ = run_journey(
        *PROVIDERS[1],
        [lambda r: ("apply_library_reference", dict(GAS)), lambda r: (None, {})],
        MESSAGE,
        on_frame=on_frame,
    )
    if layer == "edit_card":
        assert "edit_preview_stale" in str(results) and ANOTHER in str(results), results
    else:
        assert "confirmation_revoked" in str(results), results
    assert PyPSAService.get_loaded_project() == OTHER
    _unchanged(moved["before"])
    assert first.generators.equals(first_inputs)
