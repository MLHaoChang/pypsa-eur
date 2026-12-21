"""Assistant-assurance 06, A5.2 S6b: Economics and Products prove the data
they displayed.

Economics reads the asset economics and the LCOH section, Products the process
view, the LCOH and the LCOA, each under one guard from one run, and binds each
part's hash and state: shown, not run (its route answered 204; the process
view's `available: false`) or unreadable (its source raised), never collapsed
(GK B S1). Each view re-checks the run after its reads and refuses a run that
moved under it (GK B S4). Exports renders no result figure and stays unbound
(GK B (109) S9). Expected figures are literals from the hand network below,
never from the adapter.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import pathlib

import pytest
from fastapi import Response

from harness import displayed_adapters, navigation
from routers import product_cost, results
from routers.results_displayed import canonical
from services import chat_tools, result_views
from tests.test_aa06_displayed_s3a import _ack_body, _issue, _outcome, _turn
from tests.test_process_results import _hb_network
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TABS = ["economics", "products"]
PARTS = {
    "economics": displayed_adapters.ECONOMICS_PARTS,
    "products": displayed_adapters.PRODUCTS_PARTS,
}
# Each part and the old route the tab read it from.
ROUTES = {
    "asset_economics": "asset_economics",
    "lcoh": "lcoh",
    "process_view": "process_view",
    "lcoa": "lcoa",
}
TABLE = pathlib.Path(__file__).parents[2] / (
    "frontend/src/utils/displayedBindingKeys.json"
)


# ── Hand network ────────────────────────────────────────────────────────────
# test_process_results' Haber-Bosch chain, solved over 6 h: an electrolyser
# `elz` (the LCOH row), a process unit `hb` on the NH3 bus (4 of 6 hours
# running) making 120 MWh = 120 / 5.166 = 23.2288 t NH3, priced by the LCOA at
# its fixed cost only (electricity is cut while it would run dear).


@functools.lru_cache(maxsize=1)
def _hand():
    return _hb_network()


def _solved(ctx):
    ctx.network = copy.deepcopy(_hand())
    ctx.solver_state.update(status="completed", condition="optimal")
    return ctx


@pytest.fixture
def solved(baseline):  # noqa: F811
    return _solved(baseline[0])


def _get(client, tab, **params):
    return client.get(f"/api/results/displayed/{tab}", params=params or None)


def _sha(payload):
    return hashlib.sha256(canonical(payload).encode()).hexdigest()


def _old(client, route):
    response = client.get(f"/api/results/{route}")
    return None if response.status_code == 204 else response.json()


def _ack_ok(client, ack):
    response = client.post("/api/chat/ui-ack", json=_ack_body(ack))
    assert response.status_code == 200, response.text
    assert response.json()["verification"] == "browser_displayed_data"


def _refused_409(client, body, action_id):
    response = client.post("/api/chat/ui-ack", json=body)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_kind"] == "ui_ack_mismatch"
    assert _outcome(client, action_id) == "submitted"


def _boom(*_a):
    raise RuntimeError("the source cannot be read")


def _not_run(*_a):
    return Response(status_code=204)


def _resolve(ctx):
    # The same inputs, other figures: the Haber-Bosch unit runs one more hour
    # and the site prices move.
    n = ctx.network
    n.links_t.p0.loc[n.snapshots[2], "hb"] = 1.0
    n.links_t.p1.loc[n.snapshots[2], "hb"] = -4.0
    n.buses_t.marginal_price.loc[:, "el"] += 1.0


def _input_edit(ctx):
    ctx.network.links.loc["elz", "capital_cost"] = 1200.0


# ── Hand oracle and byte-equal parity with the old routes ───────────────────


@pytest.mark.parametrize("tab", TABS)
def test_the_view_is_every_old_route_byte_equal(client, solved, tab):
    body = _get(client, tab).json()
    data, binding = body["data"], body["binding"]
    assert list(data) == list(PARTS[tab])
    for part in PARTS[tab]:
        assert canonical(data[part]) == canonical(_old(client, ROUTES[part])), part
        assert binding[f"{part}_sha256"] == _sha(data[part])
        assert binding[f"{part}_state"] == "shown"
    assert binding["data_sha256"] == _sha(data)


def test_the_hand_oracle(client, solved):
    economics = _get(client, "economics").json()["data"]
    products = _get(client, "products").json()["data"]
    assert [r["name"] for r in economics["lcoh"]["rows"]] == ["elz"]
    assert "hb" in {r["name"] for r in economics["asset_economics"]["links"]}
    (made,) = products["process_view"]["products"]
    assert made["bus"] == "nh3"
    assert made["production"]["t"] == pytest.approx(120.0 / 5.166)
    (unit,) = products["process_view"]["process_units"]
    assert (unit["name"], unit["running_hours"], unit["weighted_hours"]) == (
        "hb",
        4.0,
        6.0,
    )
    assert products["lcoa"]["total"]["buses"] == ["nh3"]
    assert products["lcoa"]["total"]["nh3_t"] == pytest.approx(120.0 / 5.166)
    # The same LCOH payload in both tabs.
    assert products["lcoh"] == economics["lcoh"]


@pytest.mark.parametrize("tab", TABS)
def test_an_unsolved_project_answers_204_like_the_old_routes(client, baseline, tab):  # noqa: F811
    assert _get(client, tab).status_code == 204


# ── GK B S1: each part shown, not run or unreadable, never collapsed ────────


def test_an_unreadable_lcoh_on_economics_is_not_no_electrolysers(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_lcoh", _boom)
    body = _get(client, "economics").json()
    assert body["binding"]["lcoh_state"] == "unreadable"
    assert body["binding"]["asset_economics_state"] == "shown"
    assert body["data"]["lcoh"] is None


def test_every_economics_part_unreadable_serves_its_states_never_204(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_asset_economics", _boom)
    monkeypatch.setattr(results, "get_lcoh", _boom)
    response = _get(client, "economics")
    assert response.status_code == 200
    binding = response.json()["binding"]
    assert (binding["asset_economics_state"], binding["lcoh_state"]) == (
        "unreadable",
        "unreadable",
    )


def test_economics_not_run_answers_204_with_its_results_state(
    client, solved, monkeypatch
):
    stale = Response(status_code=204, headers={"X-Results-State": "out_of_date"})
    monkeypatch.setattr(results, "get_asset_economics", lambda: stale)
    monkeypatch.setattr(results, "get_lcoh", _not_run)
    response = _get(client, "economics")
    assert response.status_code == 204
    assert response.headers["X-Results-State"] == "out_of_date"


def test_an_lcoh_not_run_beside_shown_assets_keeps_its_state(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_lcoh", _not_run)
    binding = _get(client, "economics").json()["binding"]
    assert (binding["asset_economics_state"], binding["lcoh_state"]) == (
        "shown",
        "not_run",
    )


@pytest.mark.parametrize(
    "part,module,name",
    [
        ("process_view", results, "get_process_view"),
        ("lcoh", results, "get_lcoh"),
        ("lcoa", product_cost, "get_lcoa"),
    ],
)
def test_one_products_part_unreadable_keeps_the_others_shown(
    client, solved, monkeypatch, part, module, name
):
    monkeypatch.setattr(module, name, _boom)
    body = _get(client, "products").json()
    for other in PARTS["products"]:
        assert body["binding"][f"{other}_state"] == (
            "unreadable" if other == part else "shown"
        )
    assert body["data"][part] is None


def test_every_products_part_unreadable_serves_its_states_never_204(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_process_view", _boom)
    monkeypatch.setattr(results, "get_lcoh", _boom)
    monkeypatch.setattr(product_cost, "get_lcoa", _boom)
    response = _get(client, "products")
    assert response.status_code == 200
    binding = response.json()["binding"]
    assert {binding[f"{p}_state"] for p in PARTS["products"]} == {"unreadable"}


def test_a_process_view_not_available_is_not_run_and_bound_as_null(
    client, solved, monkeypatch
):
    monkeypatch.setattr(
        results,
        "get_process_view",
        lambda: {"available": False, "products": [], "process_units": []},
    )
    monkeypatch.setattr(results, "get_lcoh", _boom)
    monkeypatch.setattr(product_cost, "get_lcoa", _not_run)
    body = _get(client, "products").json()
    assert body["binding"]["process_view_state"] == "not_run"
    assert body["data"]["process_view"] is None
    assert body["binding"]["lcoh_state"] == "unreadable"


@pytest.mark.parametrize("shown", ["lcoh", "lcoa"])
def test_a_process_view_not_run_beside_a_shown_cost_is_refused_409(
    client, solved, monkeypatch, shown
):
    """GK B (110) ask 3: every part reads one run, so a process view not run
    beside a shown cost is two runs' answers. Nothing is served: the tab never
    binds a cost it renders as "not solved"."""
    monkeypatch.setattr(
        results,
        "get_process_view",
        lambda: {"available": False, "products": [], "process_units": []},
    )
    if shown != "lcoh":
        monkeypatch.setattr(results, "get_lcoh", _not_run)
    if shown != "lcoa":
        monkeypatch.setattr(product_cost, "get_lcoa", _not_run)
    response = _get(client, "products")
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == "products_run_changed"


@pytest.mark.parametrize(
    "part,state",
    [
        (None, None),
        ("process_view", "shown"),
        ("lcoh", "unreadable"),
        ("lcoa", "unreadable"),
    ],
)
def test_products_answer_204_only_when_every_part_is_not_run(
    client, solved, monkeypatch, part, state
):
    """Each part of the all-not-run gate has its own case: exactly that part
    shown or unreadable, the others not run, answers 200 with its state. (A
    cost shown beside a process view not run is refused, above.)"""
    if part != "process_view":
        monkeypatch.setattr(
            results,
            "get_process_view",
            lambda: {"available": False, "products": [], "process_units": []},
        )
    monkeypatch.setattr(results, "get_lcoh", _boom if part == "lcoh" else _not_run)
    monkeypatch.setattr(product_cost, "get_lcoa", _boom if part == "lcoa" else _not_run)
    response = _get(client, "products")
    if part is None:
        assert response.status_code == 204
        return
    assert response.status_code == 200
    binding = response.json()["binding"]
    for other in PARTS["products"]:
        assert binding[f"{other}_state"] == (state if other == part else "not_run")


# ── The ACK: rendered binding, changed run, changed binding ─────────────────


@pytest.mark.parametrize("tab", TABS)
def test_ack_of_the_rendered_default_binding_is_displayed_data(client, solved, tab):
    _, ack = _issue(solved, tab)
    assert ack["version"] == 2
    assert ack["source_binding"] == _get(client, tab).json()["binding"]
    _ack_ok(client, ack)


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("change", [_resolve, _input_edit])
def test_ack_after_a_resolve_or_an_input_edit_is_refused(client, solved, tab, change):
    _, ack = _issue(solved, tab)
    change(solved)
    assert _get(client, tab).json()["binding"] != ack["source_binding"]
    _refused_409(client, _ack_body(ack), ack["action_id"])


@pytest.mark.parametrize("tab", TABS)
def test_ack_after_a_project_switch_is_refused(client, solved, tab):
    _, ack = _issue(solved, tab)
    original = solved.project_uuid
    solved.project_uuid = "00000000-0000-4000-8000-000000000001"
    try:
        assert client.post("/api/chat/ui-ack", json=_ack_body(ack)).status_code == 409
    finally:
        solved.project_uuid = original
    assert _outcome(client, ack["action_id"]) == "submitted"


@pytest.mark.parametrize(
    "tab,field,value",
    [
        *[(t, f"{p}_sha256", "0" * 64) for t in TABS for p in PARTS[t]],
        *[(t, f"{p}_state", "unreadable") for t in TABS for p in PARTS[t]],
        ("economics", "data_sha256", "0" * 64),
        ("products", "data_sha256", "0" * 64),
    ],
)
def test_ack_of_another_part_hash_or_state_is_refused_409(
    client, solved, tab, field, value
):
    _, ack = _issue(solved, tab)
    body = copy.deepcopy(_ack_body(ack))
    body["source_binding"][field] = value
    assert displayed_adapters.valid_binding(
        displayed_adapters.ADAPTERS[tab], body["source_binding"]
    )
    _refused_409(client, body, ack["action_id"])


@pytest.mark.parametrize(
    "tab,change",
    [
        ("economics", {"drop": "lcoh_state"}),
        ("economics", {"drop": "asset_economics_sha256"}),
        ("economics", {"add": ("window_from", 0)}),
        ("economics", {"set": ("lcoh_sha256", None)}),
        ("products", {"drop": "lcoa_sha256"}),
        ("products", {"add": ("extra_sha256", "0" * 64)}),
        ("products", {"set": ("process_view_state", 1)}),
    ],
)
def test_a_malformed_binding_is_refused_422(client, solved, tab, change):
    _, ack = _issue(solved, tab)
    body = copy.deepcopy(_ack_body(ack))
    binding = body["source_binding"]
    if "drop" in change:
        binding.pop(change["drop"])
    if "add" in change:
        binding[change["add"][0]] = change["add"][1]
    if "set" in change:
        binding[change["set"][0]] = change["set"][1]
    assert client.post("/api/chat/ui-ack", json=body).status_code == 422
    assert _outcome(client, ack["action_id"]) == "submitted"


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize("params", [{"source": "lopf"}, {"from": 0}])
def test_any_source_or_window_is_refused_or_ignored(client, solved, tab, params):
    response = _get(client, tab, **params)
    if "source" in params:
        assert response.status_code == 422
    else:
        # No window on these tabs: an unknown query parameter changes nothing.
        assert response.json()["binding"] == _get(client, tab).json()["binding"]


# ── GK B S4: a run moved under the read is refused ──────────────────────────

_LAST_READ = {
    "economics": (results, "get_lcoh"),
    "products": (product_cost, "get_lcoa"),
}


def _during_last_read(monkeypatch, tab, change):
    module, name = _LAST_READ[tab]
    original = getattr(module, name)

    def read(*args):
        out = original(*args)
        change()
        return out

    monkeypatch.setattr(module, name, read)


@pytest.mark.parametrize("tab", TABS)
@pytest.mark.parametrize(
    "how", ["another_network", "same_input_copy", "input_edit_in_place"]
)
def test_a_run_moved_during_the_read_is_refused_409(
    client, solved, monkeypatch, tab, how
):
    def change():
        if how == "another_network":
            _solved(solved)
        elif how == "same_input_copy":
            # GK B (109) R16: study_solve.keep swaps in a copy with the same
            # inputs and source; only the network's identity tells them apart.
            solved.network = copy.copy(solved.network)
        else:
            _input_edit(solved)

    _during_last_read(monkeypatch, tab, change)
    response = _get(client, tab)
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == f"{tab}_run_changed"


# ── Read-to-words ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["asset_economics", "lcoh"])
def test_an_economics_read_names_only_the_part_read(client, solved, kind):
    turn, ack = _issue(solved, "economics")
    turn.note_read(
        "get_results", chat_tools.get_results(result_kind=kind), {"result_kind": kind}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == (f"showing {kind}", [kind])


def test_a_process_view_read_names_only_the_process_view(client, solved):
    turn, ack = _issue(solved, "products")
    turn.note_read("get_process_view", chat_tools.get_process_view(), {})
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == ("showing process_view", ["process_view"])


def test_a_read_of_another_run_differs(client, solved):
    turn = _turn(solved)
    turn.note_read(
        "get_results",
        chat_tools.get_results(result_kind="asset_economics"),
        {"result_kind": "asset_economics"},
    )
    _resolve(solved)
    ack = navigation.issue(
        turn, {"kind": "navigate", "panel_id": "results", "results_tab": "economics"}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {"available": False, "products": [], "process_units": []},
        {"available": True, "products": []},
        {"available": True, "products": [], "process_units": [], "x": 1},
    ],
)
def test_the_process_view_read_ref_claims_only_a_solved_process_view(result):
    assert displayed_adapters.ADAPTERS["products"].read_ref(result) is None


def test_a_solved_process_view_of_exactly_its_keys_is_claimed():
    ref = displayed_adapters.ADAPTERS["products"].read_ref
    assert ref({"available": True, "products": [], "process_units": []}) is not None


@pytest.mark.parametrize("kind", ["lcoa", "process_view", "cost_breakdown"])
def test_no_get_results_read_of_another_kind_claims_economics(kind):
    ref = displayed_adapters.ADAPTERS["economics"].kind_read_ref
    assert ref({"rows": []}, kind) is None
    assert ref({"status": "no_data"}, "lcoh") is None


# ── Registry and the shared key table (GK B S6) ─────────────────────────────


def test_the_s6b_views_claim_displayed_data_and_the_registry_holds():
    views = {v.tab: v for v in result_views.RESULT_VIEWS}
    for tab in TABS:
        assert views[tab].verification == "displayed_data"
        assert (
            displayed_adapters.for_target({"panel_id": "results", "results_tab": tab})
            is displayed_adapters.ADAPTERS[tab]
        )
    displayed_adapters.check_registry(result_views.RESULT_VIEWS)


def test_exports_stays_unbound():
    """GK B (109) S9: Exports shows no result figure, so nothing to attest."""
    assert "exports" not in displayed_adapters.ADAPTERS
    assert result_views.for_results_tab("exports") is None


@pytest.mark.parametrize("tab", TABS)
def test_the_served_binding_has_exactly_the_tables_keys(client, solved, tab):
    table = json.loads(TABLE.read_text())["tabs"]
    assert sorted(_get(client, tab).json()["binding"]) == sorted(table[tab])
    assert sorted(table[tab]) == sorted(displayed_adapters.ADAPTERS[tab].binding_keys)


def test_a_204_carries_the_gate_parts_results_state_never_another_parts(
    client, solved, monkeypatch
):
    # Review #4: the LCOH's own state never stands in for the asset economics'.
    monkeypatch.setattr(results, "get_asset_economics", _not_run)
    monkeypatch.setattr(
        results,
        "get_lcoh",
        lambda: Response(status_code=204, headers={"X-Results-State": "out_of_date"}),
    )
    response = _get(client, "economics")
    assert response.status_code == 204
    assert "X-Results-State" not in response.headers


# ── GK B (109) plan conditions E1–E4 ────────────────────────────────────────


def test_assets_not_run_beside_a_shown_lcoh_serve_the_states_never_204(
    client, solved, monkeypatch
):
    """E1: 204 only when every Economics part is not run."""
    monkeypatch.setattr(results, "get_asset_economics", _not_run)
    response = _get(client, "economics")
    assert response.status_code == 200
    binding = response.json()["binding"]
    assert (binding["asset_economics_state"], binding["lcoh_state"]) == (
        "not_run",
        "shown",
    )


@pytest.mark.parametrize(
    "served,state",
    [
        ({"available": False, "products": [], "process_units": []}, "not_run"),
        # An error-shaped or partial payload is served as it is, never "not run".
        ({"available": False, "error": "dispatch unreadable"}, "shown"),
        (
            {"available": False, "products": [{"bus": "x"}], "process_units": []},
            "shown",
        ),
    ],
)
def test_only_the_routes_own_no_data_answer_is_not_run(
    client, solved, monkeypatch, served, state
):
    """E2: `available: false` is "not run" only as the route's no-data branch
    answers it; a raise is "unreadable" (the two states differ)."""
    # The costs unreadable, so a process view not run is served with its states.
    monkeypatch.setattr(results, "get_lcoh", _boom)
    monkeypatch.setattr(product_cost, "get_lcoa", _boom)
    monkeypatch.setattr(results, "get_process_view", lambda: served)
    assert _get(client, "products").json()["binding"]["process_view_state"] == state
    monkeypatch.setattr(results, "get_process_view", _boom)
    assert (
        _get(client, "products").json()["binding"]["process_view_state"] == "unreadable"
    )


def test_the_routes_no_data_answer_is_the_one_the_view_maps():
    from routers import results_displayed

    assert results_displayed._PROCESS_VIEW_NOT_RUN == {
        "available": False,
        "products": [],
        "process_units": [],
    }


def test_a_unit_basis_change_moves_the_binding_and_the_old_ack_is_refused(
    client, solved
):
    """E3: the t basis (MWh per t on the product bus) is in the hashed
    payloads; the currency is the constant "EUR" in all of them."""
    _, ack = _issue(solved, "products")
    before = ack["source_binding"]
    solved.network.buses.loc["nh3", "mwh_per_t"] = 5.0
    after = _get(client, "products").json()
    assert after["data"]["process_view"]["products"][0]["production"]["t"] == (
        pytest.approx(120.0 / 5.0)
    )
    for part in ("process_view", "lcoa"):
        assert after["binding"][f"{part}_sha256"] != before[f"{part}_sha256"], part
    _refused_409(client, _ack_body(ack), ack["action_id"])
    for tab in TABS:
        data = _get(client, tab).json()["data"]
        assert data["lcoh"]["currency"] == "EUR"


def test_both_tabs_bind_one_lcoh_for_one_run(client, solved):
    """E4: the LCOH is read through the same function in both tabs."""
    economics = _get(client, "economics").json()["binding"]
    products = _get(client, "products").json()["binding"]
    assert economics["lcoh_sha256"] == products["lcoh_sha256"]


@pytest.mark.parametrize(
    "tab,module,name",
    [
        ("economics", results, "get_asset_economics"),
        ("economics", results, "get_lcoh"),
        ("products", results, "get_lcoh"),
        ("products", product_cost, "get_lcoa"),
    ],
)
def test_a_currency_change_in_a_served_part_moves_its_sha_and_the_old_ack_is_refused(
    client, solved, monkeypatch, tab, module, name
):
    """E3 (GK B NOT OK 2): the currency field sits inside the hashed bytes."""
    _, ack = _issue(solved, tab)
    original = getattr(module, name)

    def in_usd(*args):
        return {**original(*args), "currency": "USD"}

    monkeypatch.setattr(module, name, in_usd)
    part = {"get_asset_economics": "asset_economics", "get_lcoh": "lcoh"}.get(
        name, "lcoa"
    )
    after = _get(client, tab).json()
    assert after["data"][part]["currency"] == "USD"
    assert after["binding"][f"{part}_sha256"] != ack["source_binding"][f"{part}_sha256"]
    _refused_409(client, _ack_body(ack), ack["action_id"])
