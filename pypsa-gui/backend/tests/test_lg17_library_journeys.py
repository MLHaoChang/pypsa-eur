"""LG-17 PR1: bounded library use across HTTP and scripted chat (tests only).

Drives the real route and the real chat loop (scripted provider over a mocked
wire, `oj-grid`), and asserts "nothing moved" after every refusal, denial,
cancel and stale card. Each test names the guard it pins.
"""

# ruff: noqa: F811
import copy

import pytest

from services import chat_tools
from services.asset_schema import provenance as P
from services.pypsa_service import PyPSAService
from tests.journey_wire import run_journey
from tests.test_oj05_selected_line_edit_journey import oj_grid  # noqa: F401
from tests.test_workflow_provider_parity import PROVIDERS
from tests.test_workflow_tools import helpers_state  # noqa: F401

ROUTE = "/api/network/library_reference"
PREVIEW, APPLY = "/api/library_reference/preview", f"{ROUTE}/apply"
GAS = {
    "component_class": "Generator",
    "name": "Gas",
    "technology": "onwind",
    "projection_year": 2030,
    "confirm": ["money_year"],
}
MESSAGE = "Apply the onwind reference to Gas."


def _snapshot(client, session_ctx):
    """Everything an apply could move: inputs, revision, provenance, undo depth."""
    n = PyPSAService.get_network()
    return {
        "generators": n.generators.copy(deep=True),
        "links": n.links.copy(deep=True),
        "revision": session_ctx(client).network_revision,
        "provenance": copy.deepcopy(P.get(n, "Generator", "Gas")),
        "undo": client.get("/api/network/undo/info").json()["depth"],
    }


def _same(a, b):
    assert a["generators"].equals(b["generators"]) and a["links"].equals(b["links"])
    assert (a["revision"], a["provenance"], a["undo"]) == (
        b["revision"],
        b["provenance"],
        b["undo"],
    )


def _decide(decision, cards):
    def on_frame(event, data):
        if event == "tool_pending_confirmation":
            cards.append(data)
            if decision == "cancel":
                chat_tools.chat_session().abort_event.set()
            else:
                chat_tools.chat_session().record_decision(
                    data["confirmation_token"], decision
                )

    return on_frame


def _steps():
    return [lambda r: ("apply_library_reference", dict(GAS)), lambda r: (None, {})]


# ── LG-17-01: a preview during a retained solve moves nothing (route guard: preview is a read) ──


def test_preview_with_a_retained_solve_moves_nothing_and_labels_the_source(
    client, session_ctx, oj_grid
):  # noqa: F811
    before = _snapshot(client, session_ctx)
    assert chat_tools.dispatch_status()["results_current"] is True
    body = client.post(PREVIEW, json=GAS).json()
    status = chat_tools.dispatch_status()
    assert (
        status["results_current"] is True
        and status["inputs_changed_since_solve"] is False
    )
    card = body["card"]
    assert (
        body["missing"] == []
        and card["tool"] == "apply_library_reference"
        and card["digest"]
    )
    fields = {row["field"] for row in card["rows"]}
    assert {
        "licence",
        "overnight_cost",
    } <= fields  # source/licence and old/new rows are shown
    assert any(row.get("reference") for row in card["rows"] if row["role"] == "typed")
    _same(before, _snapshot(client, session_ctx))


# ── LG-17-02: approve writes once; deny and cancel move nothing; chat and HTTP agree ──


@pytest.mark.parametrize("decision", ["deny", "cancel"])
def test_a_denied_or_cancelled_chat_apply_moves_nothing_and_cannot_be_replayed(  # noqa: F811
    client, session_ctx, oj_grid, decision
):
    before, cards = _snapshot(client, session_ctx), []
    _, results, frames, session = run_journey(
        *PROVIDERS[1], _steps(), MESSAGE, on_frame=_decide(decision, cards)
    )
    assert len(cards) == 1
    assert "_edit_receipt" not in str(results)
    _same(before, _snapshot(client, session_ctx))
    # a late approval of the answered card writes nothing (a deny spends the token; a cancel leaves no waiter)
    try:
        session.record_decision(cards[0]["confirmation_token"], "approve")
    except Exception as exc:  # noqa: BLE001
        assert getattr(exc, "status_code", None) in (404, 409)
    _same(before, _snapshot(client, session_ctx))


def test_an_approved_chat_apply_writes_once_and_matches_the_http_card(
    client, session_ctx, oj_grid
):  # noqa: F811
    http_card = client.post(PREVIEW, json=GAS).json()["card"]
    before, cards = _snapshot(client, session_ctx), []
    _, results, _, _ = run_journey(
        *PROVIDERS[1], _steps(), MESSAGE, on_frame=_decide("approve", cards)
    )
    moved = _snapshot(client, session_ctx)
    assert len(cards) == 1 and moved["undo"] == before["undo"] + 1
    assert moved["revision"] != before["revision"]
    chat_card = cards[0]["edit_card"]
    # same digest, rows and receipt basis from both entry points; fields only one side returns are named
    assert chat_card["digest"] == http_card["digest"]
    assert chat_card["rows"] == http_card["rows"]
    # the full result is spilled; its preview leads with the receipt (outcome and digest)
    preview = results[0]["preview"]
    assert '"outcome": "verified"' in preview and chat_card["digest"] in preview
    n = PyPSAService.get_network()
    typed = {row["field"]: row for row in http_card["rows"] if row["role"] == "typed"}
    assert n.generators.at["Gas", "overnight_cost"] == typed["overnight_cost"]["new"]
    assert P.get(n, "Generator", "Gas")["overnight_cost"]["source"]
    # re-applying the spent HTTP card: the asset moved, so the digest is stale on every run
    after = _snapshot(client, session_ctx)
    r = client.post(APPLY, json={**GAS, "digest": http_card["digest"]})
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "edit_preview_stale"
    )
    _same(after, _snapshot(client, session_ctx))


# ── LG-17-03: an edit after the digest was taken refuses; another org never sees the reference ──


def test_a_local_edit_after_the_preview_refuses_and_keeps_the_edit(
    client, session_ctx, oj_grid
):  # noqa: F811
    card = client.post(PREVIEW, json=GAS).json()["card"]  # digest taken first
    PyPSAService.get_network().generators.at["Gas", "overnight_cost"] = (
        777.0  # then the local edit
    )
    before = _snapshot(client, session_ctx)
    r = client.post(APPLY, json={**GAS, "digest": card["digest"]})
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "edit_preview_stale"
    )
    _same(before, _snapshot(client, session_ctx))
    assert PyPSAService.get_network().generators.at["Gas", "overnight_cost"] == 777.0


def test_another_component_with_the_same_digest_refuses(client, session_ctx, oj_grid):  # noqa: F811
    card = client.post(PREVIEW, json=GAS).json()["card"]
    before = _snapshot(client, session_ctx)
    r = client.post(APPLY, json={**GAS, "name": "Solar", "digest": card["digest"]})
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "edit_preview_stale"
    )
    _same(before, _snapshot(client, session_ctx))


# ── LG-17-04: missing evidence is refused by literal kind and moves nothing ──

REFUSALS = [
    (
        "reference_display_only",
        {
            "component_class": "StorageUnit",
            "name": "Battery",
            "technology": "li-ion-utility",
            "projection_year": 2030,
        },
    ),
    (
        "reference_target_unsupported",
        {
            "component_class": "Store",
            "name": "H2 tank",
            "technology": "onwind",
            "projection_year": 2030,
        },
    ),
    ("reference_confirmation_needed", {k: v for k, v in GAS.items() if k != "confirm"}),
]


@pytest.mark.parametrize("kind,args", REFUSALS, ids=[row[0] for row in REFUSALS])
def test_a_refusal_names_its_kind_and_moves_nothing(
    client, session_ctx, oj_grid, kind, args
):  # noqa: F811
    before = _snapshot(client, session_ctx)
    r = client.post(APPLY, json={**args, "digest": "never-shown"})
    assert r.status_code in (404, 409, 422), r.text
    assert r.json()["detail"]["error_kind"] == kind, r.text
    _same(before, _snapshot(client, session_ctx))
    # and in chat: the scripted model gets the refusal, not a value
    _, results, frames, _ = run_journey(
        *PROVIDERS[1],
        [lambda r: ("apply_library_reference", args), lambda r: (None, {})],
        MESSAGE,
        on_frame=_decide("approve", []),
    )
    # the model is given a literal refusal. StorageUnit and Store are outside the tool's
    # component_class enum, so chat refuses those at the schema guard before the handler.
    chat_kind = (
        kind if args["component_class"] == "Generator" else "required_guard_failed"
    )
    assert chat_kind in str(results[0]), results[0]
    assert "_edit_receipt" not in str(results)
    _same(before, _snapshot(client, session_ctx))


# ── LG-17-03: a project switch between preview and apply ──


def _open_identical_other_project(client, api_project, install_network):
    """A real second project whose Gas rows equal oj-grid's, opened as the live one."""
    from tests.oj_grid import build_oj_grid

    install_network(build_oj_grid(), name="lg17-other")
    r = client.post("/api/projects/lg17-other", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("entry", ["http", "chat"])
def test_a_card_shown_for_one_project_refuses_in_another_and_moves_nothing(
    client, session_ctx, api_project, install_network, oj_grid, entry
):
    """LG-17a: a card applied after a switch to a project with identical rows refuses, and
    neither project moves. HTTP refuses `edit_preview_stale` (the card binds its project); the
    chat approval refuses earlier, `confirmation_revoked` (the restriction snapshot holds the
    project), and the card bind behind it is pinned in test_lg17a_card_binds_project."""
    from services import network_lengths

    first = PyPSAService.get_network()
    first_dir = network_lengths.active_project_dir()
    first_inputs = first.generators.copy(deep=True), first.links.copy(deep=True)
    first_provenance = copy.deepcopy(P.get(first, "Generator", "Gas"))
    moved = {}
    if entry == "http":
        card = client.post(PREVIEW, json=GAS).json()["card"]
        _open_identical_other_project(client, api_project, install_network)
        moved["before"] = _snapshot(client, session_ctx)
        r = client.post(APPLY, json={**GAS, "digest": card["digest"]})
        assert r.status_code == 409, r.text
        assert r.json()["detail"]["error_kind"] == "edit_preview_stale"
    else:

        def on_frame(event, data):
            if event == "tool_pending_confirmation":
                _open_identical_other_project(client, api_project, install_network)
                moved["before"] = _snapshot(client, session_ctx)
                chat_tools.chat_session().record_decision(
                    data["confirmation_token"], "approve"
                )

        _, results, _, _ = run_journey(
            *PROVIDERS[1], _steps(), MESSAGE, on_frame=on_frame
        )
        assert "confirmation_revoked" in str(results), results
    _same(moved["before"], _snapshot(client, session_ctx))
    assert PyPSAService.get_loaded_project() == "lg17-other"
    switched_dir = network_lengths.active_project_dir()
    assert switched_dir is not None and switched_dir != first_dir
    assert switched_dir.name.startswith("lg17-other")
    assert PyPSAService.get_network() is not first
    assert first.generators.equals(first_inputs[0]) and first.links.equals(
        first_inputs[1]
    )
    assert P.get(first, "Generator", "Gas") == first_provenance
