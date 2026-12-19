"""Assistant-assurance 06, A5.2 S6a: Summary, Lost load and FMEA prove the
data they displayed.

Summary reads its six parts under one guard from one run and binds each
part's hash and state: shown, not run (its route answered 204) or unreadable
(its source raised), never collapsed (GK B S1). Lost load binds its window,
validated against the solved axis (GK B S2), and the adequacy report its
empty-table words read. FMEA binds the computed modes and the project
worksheet the browser merges them with (GK B S3). Each view re-checks the run
after its reads and refuses a run that moved under it (GK B S4). Expected
figures are literals from the hand network below, each part's distinct
(GK B S5), never from the adapter.
"""

from __future__ import annotations

import copy
import hashlib
import json
import pathlib

import pandas as pd
import pytest
from fastapi import HTTPException, Response

from harness import displayed_adapters, navigation
from routers import results
from routers.results_displayed import canonical
from services import chat_tools, result_views
from services.adequacy.worksheet import load_worksheet, save_worksheet
from services.network_lengths import active_project_dir
from tests.test_aa06_displayed_s3a import _ack_body, _issue, _outcome, _turn
from tests.test_aa06_displayed_s3b1 import _input_edit, _resolve, _site
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401

TABS = ["summary", "lostload", "fmea"]
SUMMARY_PARTS = displayed_adapters.SUMMARY_PARTS
# Each Summary part and the old route the tab read it from.
SUMMARY_ROUTES = {
    "statistics": "statistics",
    "cost_breakdown": "cost_breakdown",
    "emissions": "emissions",
    "lost_load": "lost_load",
    "reserve_margin": "reserve_margin",
    "adequacy": "adequacy",
}
TABLE = pathlib.Path(__file__).parents[2] / (
    "frontend/src/utils/displayedBindingKeys.json"
)


# ── Hand network ────────────────────────────────────────────────────────────
# S3b-1's site (load 6, 5, 6 MW; PV 10 MW at 100/50/0 %; grid at 50 €/MWh; a
# 2 MW, 2 MWh battery):  pv 8, 5, 0   grid 0, 0, 4   battery -2, 0, +2.
# Distinct per part (GK B S5):
#   emissions: grid at 0.25 tCO2/MWh → 4 MWh × 0.25 = 1.0 t
#   lost load: the VoLL capture, 0, 3.0, 1.5 MW at the site bus (2 shed hours)
#   reserve margin and adequacy: solved without either (configured false)
#   fmea modes: one hand mode, 7.5 MW for 0.25 h/a
#   worksheet: one manual row, "cable_fault", 0.4/a × 150 000 € = 60 000 €/a


MODES = {
    "per_mode": [{"mode_id": "gen:pv", "mw": 7.5, "hours_per_year": 0.25}],
    "source": "live",
    "voll_eur_per_mwh": None,
    "sweep_status": None,
}
MANUAL = {
    "mode_id": "manual:cable_fault",
    "component_class": "Network",
    "name": "cable_fault",
    "failure_class": "D",
    "occurrence_per_year": 0.4,
    "occurrence_basis": "expert",
    "severity_eur": 1.5e5,
    "criticality_eur_per_year": 6.0e4,
    "in_metric_scope": False,
    "mitigability": "spare cable on site",
    "engine": "expert",
    "fidelity": "expert_judgement",
}


def _solved(ctx):
    n = _site()
    n.carriers.loc["grid", "co2_emissions"] = 0.25
    ctx.network = n
    ctx.solver_state.update(status="completed", condition="optimal")
    ctx.solver_state["last_lost_load"] = {
        "lost_load_t": pd.DataFrame({"site": [0.0, 3.0, 1.5]}, index=n.snapshots),
        "voll_eur_per_mwh": 1000.0,
    }
    return ctx


@pytest.fixture
def solved(baseline, monkeypatch):  # noqa: F811
    # The COPT engine needs outage data the hand site has none of; the hand
    # modes stand in at the service both the old route and the view call.
    from services.adequacy import copt_endpoint

    monkeypatch.setattr(
        copt_endpoint, "build_fmea_modes_payload", lambda *a, **k: copy.deepcopy(MODES)
    )
    return _solved(baseline[0])


def _get(client, tab, **params):
    return client.get(f"/api/results/displayed/{tab}", params=params or None)


def _sha(payload):
    return hashlib.sha256(canonical(payload).encode()).hexdigest()


def _old(client, route, **params):
    response = client.get(f"/api/results/{route}", params=params or None)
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


def _edit_worksheet(rows):
    directory = active_project_dir()
    current = load_worksheet(directory)
    save_worksheet(directory, manual_rows=rows, overlays=current["overlays"])


# ── Hand oracle and byte-equal parity with the old routes ───────────────────


def test_summary_view_is_every_old_route_byte_equal_and_the_hand_oracle(client, solved):
    body = _get(client, "summary").json()
    data, binding = body["data"], body["binding"]
    assert list(data) == list(SUMMARY_PARTS)
    for part, route in SUMMARY_ROUTES.items():
        assert canonical(data[part]) == canonical(_old(client, route)), part
        assert binding[f"{part}_sha256"] == _sha(data[part])
        assert binding[f"{part}_state"] == "shown"
    assert binding["data_sha256"] == _sha(data)
    # Hand values, part by part.
    assert data["emissions"]["total_tCO2"] == pytest.approx(1.0)
    assert data["cost_breakdown"]["opex"] == pytest.approx(200.0)
    assert [row[0] for row in data["lost_load"]["data"]] == [0.0, 3.0, 1.5]
    assert data["lost_load"]["shed_hours"]["total"] == 2.0
    grid = next(r for r in data["statistics"] if r["level_1"] == "grid")
    assert grid["Supply"] == pytest.approx(4.0)
    assert data["reserve_margin"]["configured"] is False
    assert data["adequacy"]["configured"] is False


@pytest.mark.parametrize("window", [None, {"from": 1, "to": 2}])
def test_lostload_view_is_the_old_routes_byte_equal_and_the_hand_oracle(
    client, solved, window
):
    body = _get(client, "lostload", **(window or {})).json()
    data, binding = body["data"], body["binding"]
    assert canonical(data["lost_load"]) == canonical(
        _old(client, "lost_load", **(window or {}))
    )
    assert canonical(data["adequacy"]) == canonical(_old(client, "adequacy"))
    expected = [0.0, 3.0, 1.5] if window is None else [3.0, 1.5]
    assert [row[0] for row in data["lost_load"]["data"]] == expected
    assert (binding["window_from"], binding["window_to"]) == (
        (None, None) if window is None else (1, 2)
    )
    assert binding["lost_load_sha256"] == _sha(data["lost_load"])
    assert binding["adequacy_sha256"] == _sha(data["adequacy"])
    assert binding["adequacy_state"] == "shown"


def test_fmea_view_is_the_modes_route_and_the_worksheet_route_byte_equal(
    client, solved
):
    _edit_worksheet([MANUAL])
    body = _get(client, "fmea").json()
    data, binding = body["data"], body["binding"]
    assert canonical(data["fmea_modes"]) == canonical(_old(client, "fmea_modes"))
    sheet = client.get(f"/api/projects/{solved.loaded_project}/worksheet").json()
    assert canonical(data["worksheet"]) == canonical(sheet)
    assert data["fmea_modes"]["per_mode"][0]["mw"] == 7.5
    assert data["worksheet"]["manual_rows"][0]["criticality_eur_per_year"] == 6.0e4
    assert binding["fmea_modes_sha256"] == _sha(data["fmea_modes"])
    assert binding["worksheet_sha256"] == _sha(data["worksheet"])


@pytest.mark.parametrize("tab", ["summary", "lostload"])
def test_an_unsolved_project_answers_204_like_the_old_routes(client, baseline, tab):  # noqa: F811
    assert _get(client, tab).status_code == 204


# ── GK B S1: each part shown, not run or unreadable, never collapsed ────────


def _boom():
    raise RuntimeError("the source cannot be read")


def test_a_summary_part_unreadable_and_one_not_run_keep_their_states(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_reserve_margin", _boom)
    monkeypatch.setattr(results, "get_adequacy", lambda: Response(status_code=204))
    body = _get(client, "summary").json()
    binding = body["binding"]
    assert binding["reserve_margin_state"] == "unreadable"
    assert binding["adequacy_state"] == "not_run"
    assert body["data"]["reserve_margin"] is None and body["data"]["adequacy"] is None
    for part in ("statistics", "cost_breakdown", "emissions", "lost_load"):
        assert binding[f"{part}_state"] == "shown"
    # The two null parts hash alike; only the state tells them apart, so a
    # binding claiming the other state is another view (409 at the ACK).
    assert binding["reserve_margin_sha256"] == binding["adequacy_sha256"]


def test_an_unreadable_summary_gate_serves_its_state_never_204(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_statistics", _boom)
    monkeypatch.setattr(
        results, "get_cost_breakdown", lambda: Response(status_code=204)
    )
    monkeypatch.setattr(results, "get_emissions", lambda _s: Response(status_code=204))
    response = _get(client, "summary")
    assert response.status_code == 200
    assert response.json()["binding"]["statistics_state"] == "unreadable"


def test_an_unreadable_adequacy_report_on_lost_load_is_not_no_target(
    client, solved, monkeypatch
):
    monkeypatch.setattr(results, "get_adequacy", _boom)
    binding = _get(client, "lostload").json()["binding"]
    assert binding["adequacy_state"] == "unreadable"


def test_an_ack_claiming_another_part_state_is_refused(client, solved, monkeypatch):
    monkeypatch.setattr(results, "get_reserve_margin", _boom)
    _, ack = _issue(solved, "summary")
    body = copy.deepcopy(_ack_body(ack))
    body["source_binding"]["reserve_margin_state"] = "not_run"
    _refused_409(client, body, ack["action_id"])


def test_showing_names_only_the_part_read_and_bound(client, solved, monkeypatch):
    turn, ack = _issue(solved, "summary")
    read = chat_tools.get_results(result_kind="emissions")
    turn.note_read("get_results", read, {"result_kind": "emissions"})
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert (out["say"], out["parts"]) == ("showing emissions", ["emissions"])


def test_a_read_of_a_not_run_part_claims_nothing(client, solved, monkeypatch):
    solved.solver_state.pop("last_lost_load")
    monkeypatch.setattr(results, "get_lost_load", lambda *_a: Response(status_code=204))
    turn, ack = _issue(solved, "summary")
    assert ack["source_binding"]["lost_load_state"] == "not_run"
    turn.note_read("get_results", {"status": "no_data"}, {"result_kind": "lost_load"})
    assert "summary" not in turn.reads
    _ack_ok(client, ack)
    assert navigation.display(turn, ack, wait=0)["say"] == "opened"


@pytest.mark.parametrize("kind", ["reserve_margin", "adequacy"])
def test_no_get_results_read_claims_the_reserve_margin_or_adequacy(kind):
    ref = displayed_adapters.ADAPTERS["summary"].kind_read_ref
    assert ref({"configured": False}, kind) is None


# ── The ACK: rendered binding, changed run, changed binding ─────────────────


@pytest.mark.parametrize("tab", TABS)
def test_ack_of_the_rendered_default_binding_is_displayed_data(client, solved, tab):
    _, ack = _issue(solved, tab)
    assert ack["version"] == 2
    assert ack["source_binding"] == _get(client, tab).json()["binding"]
    _ack_ok(client, ack)


@pytest.mark.parametrize(
    "tab,change",
    # Lost load shows no dispatch: its re-solve is the capture changing (below).
    [("summary", _resolve), ("summary", _input_edit), ("lostload", _input_edit)],
)
def test_ack_after_a_resolve_or_an_input_edit_is_refused(client, solved, tab, change):
    _, ack = _issue(solved, tab)
    change(solved)
    _refused_409(client, _ack_body(ack), ack["action_id"])


def test_ack_after_the_lost_load_changes_is_refused(client, solved):
    _, ack = _issue(solved, "lostload")
    solved.solver_state["last_lost_load"]["lost_load_t"].iloc[1, 0] = 2.0
    _refused_409(client, _ack_body(ack), ack["action_id"])


def test_ack_after_a_worksheet_edit_is_refused(client, solved):
    """GK B S3: the tab merges the worksheet into the rows shown."""
    _, ack = _issue(solved, "fmea")
    _edit_worksheet([MANUAL])
    _refused_409(client, _ack_body(ack), ack["action_id"])


def test_ack_after_the_modes_change_is_refused(client, solved, monkeypatch):
    from services.adequacy import copt_endpoint

    _, ack = _issue(solved, "fmea")
    moved = copy.deepcopy(MODES)
    moved["per_mode"][0]["mw"] = 8.0
    monkeypatch.setattr(
        copt_endpoint, "build_fmea_modes_payload", lambda *a, **k: moved
    )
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
        *[("summary", f"{p}_sha256", "0" * 64) for p in SUMMARY_PARTS],
        ("summary", "emissions_state", "unreadable"),
        ("lostload", "lost_load_sha256", "0" * 64),
        ("lostload", "adequacy_sha256", "0" * 64),
        ("lostload", "adequacy_state", "not_run"),
        ("lostload", "window_from", 1),  # GK B S2: valid, not the one displayed
        ("lostload", "window_to", 1),
        ("fmea", "fmea_modes_sha256", "0" * 64),
        ("fmea", "worksheet_sha256", "0" * 64),
        ("fmea", "data_sha256", "0" * 64),
    ],
)
def test_ack_of_another_part_state_or_window_is_refused_409(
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
        ("summary", {"drop": "statistics_state"}),
        ("summary", {"drop": "adequacy_sha256"}),
        ("summary", {"add": ("extra_sha256", "0" * 64)}),
        ("lostload", {"set": ("window_from", 2), "also": ("window_to", 1)}),
        ("lostload", {"set": ("window_from", -1)}),
        ("lostload", {"set": ("window_to", "1")}),
        ("lostload", {"drop": "window_to"}),
        ("fmea", {"drop": "worksheet_sha256"}),
        ("fmea", {"set": ("fmea_modes_sha256", None)}),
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
    for key in ("set", "also"):
        if key in change:
            binding[change[key][0]] = change[key][1]
    assert client.post("/api/chat/ui-ack", json=body).status_code == 422
    assert _outcome(client, ack["action_id"]) == "submitted"


# ── GK B S2: the lost-load window ───────────────────────────────────────────


@pytest.mark.parametrize(
    "params,kind",
    [
        ({"from": 2, "to": 1}, "invalid_window"),
        ({"from": 0, "to": 3}, "window_out_of_range"),
        ({"from": 3}, "window_out_of_range"),
    ],
)
def test_a_reversed_or_out_of_range_window_is_refused_422(client, solved, params, kind):
    response = _get(client, "lostload", **params)
    assert response.status_code == 422
    assert response.json()["detail"]["error_kind"] == kind


@pytest.mark.parametrize("params", [{"from": -1}, {"to": "x"}, {"source": "lopf"}])
def test_a_malformed_window_or_any_source_is_refused_422(client, solved, params):
    assert _get(client, "lostload", **params).status_code == 422


def test_the_reread_uses_the_bound_window_never_a_fresh_one(solved):
    adapter = displayed_adapters.ADAPTERS["lostload"]
    view = adapter.current(window_from=1, window_to=1)
    assert adapter.reread(view["binding"])["binding"] == view["binding"]
    assert [r[0] for r in view["data"]["lost_load"]["data"]] == [3.0]


def test_a_windowed_navigation_binds_its_window_and_acks(client, solved):
    turn = _turn(solved)
    ack = navigation.issue(
        turn,
        {
            "kind": "navigate",
            "panel_id": "results",
            "results_tab": "lostload",
            "window_from": 1,
            "window_to": 1,
        },
    )
    binding = ack["source_binding"]
    assert (binding["window_from"], binding["window_to"]) == (1, 1)
    _ack_ok(client, ack)


# ── GK B S4: the run moved mid-read ─────────────────────────────────────────


def _moving(monkeypatch, name, ctx):
    """The route `name` swaps the solved network after its own read."""
    original = getattr(results, name)

    def read(*args):
        out = original(*args)
        ctx.network = _site()
        return out

    monkeypatch.setattr(results, name, read)


@pytest.mark.parametrize("tab", ["summary", "lostload"])
def test_a_run_moved_between_read_and_check_is_refused_409(
    client, solved, monkeypatch, tab
):
    # Adequacy is each view's last read.
    _moving(monkeypatch, "get_adequacy", solved)
    response = _get(client, tab)
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == f"{tab}_run_changed"


def test_a_worksheet_written_during_the_fmea_read_is_refused_409(
    client, solved, monkeypatch
):
    from services.adequacy import copt_endpoint

    def modes(*_a, **_k):
        _edit_worksheet([MANUAL])
        return copy.deepcopy(MODES)

    monkeypatch.setattr(copt_endpoint, "build_fmea_modes_payload", modes)
    response = _get(client, "fmea")
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == "fmea_run_changed"


def test_a_run_moved_during_the_fmea_read_is_refused_409(client, solved, monkeypatch):
    _moving(monkeypatch, "get_fmea_modes", solved)
    response = _get(client, "fmea")
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == "fmea_run_changed"


def test_an_unmoved_run_reads_one_digest(solved):
    from routers import results_displayed

    assert results_displayed._run_digest() == results_displayed._run_digest()
    with pytest.raises(HTTPException) as err:
        results_displayed._same_run("summary", ("live", 1, "a"), ("live", 2, "a"))
    assert err.value.detail["error_kind"] == "summary_run_changed"


# ── Read-to-words ───────────────────────────────────────────────────────────


def test_a_lost_load_read_of_the_horizon_says_showing(client, solved):
    turn, ack = _issue(solved, "lostload")
    turn.note_read(
        "get_results",
        chat_tools.get_results(result_kind="lost_load"),
        {"result_kind": "lost_load"},
    )
    _ack_ok(client, ack)
    assert navigation.display(turn, ack, wait=0)["say"] == "showing"


def test_a_lost_load_read_of_the_horizon_differs_at_a_window(client, solved):
    turn = _turn(solved)
    turn.note_read(
        "get_results",
        chat_tools.get_results(result_kind="lost_load"),
        {"result_kind": "lost_load"},
    )
    ack = navigation.issue(
        turn,
        {
            "kind": "navigate",
            "panel_id": "results",
            "results_tab": "lostload",
            "window_from": 1,
            "window_to": 2,
        },
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


def test_an_fmea_modes_read_says_showing_with_its_scope(client, solved):
    turn, ack = _issue(solved, "fmea")
    read = chat_tools.get_adequacy_results("fmea_modes")
    turn.note_read("get_adequacy_results", read, {"kind": "fmea_modes"})
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "showing"
    assert out["read_scope"] == displayed_adapters.FMEA_SCOPE


def test_an_fmea_read_of_other_modes_differs(client, solved, monkeypatch):
    from services.adequacy import copt_endpoint

    turn = _turn(solved)
    other = copy.deepcopy(MODES)
    other["per_mode"][0]["mw"] = 9.0
    monkeypatch.setattr(
        copt_endpoint, "build_fmea_modes_payload", lambda *a, **k: other
    )
    turn.note_read(
        "get_adequacy_results",
        chat_tools.get_adequacy_results("fmea_modes"),
        {"kind": "fmea_modes"},
    )
    monkeypatch.setattr(
        copt_endpoint, "build_fmea_modes_payload", lambda *a, **k: copy.deepcopy(MODES)
    )
    ack = navigation.issue(
        turn, {"kind": "navigate", "panel_id": "results", "results_tab": "fmea"}
    )
    _ack_ok(client, ack)
    out = navigation.display(turn, ack, wait=0)
    assert out["say"] == "opened" and "differs_from_read" in out


def test_another_adequacy_kind_claims_nothing_on_fmea():
    ref = displayed_adapters.ADAPTERS["fmea"].read_ref
    assert ref({"configured": False, "engine": "lp_proxy"}) is None
    assert ref({"per_mode": [], "source": "elsewhere"}) is None


# ── Registry and the shared key table (GK B S6) ─────────────────────────────


def test_the_s6a_views_claim_displayed_data_and_the_registry_holds():
    views = {v.tab: v for v in result_views.RESULT_VIEWS}
    for tab in TABS:
        assert views[tab].verification == "displayed_data"
        assert (
            displayed_adapters.for_target({"panel_id": "results", "results_tab": tab})
            is displayed_adapters.ADAPTERS[tab]
        )
    displayed_adapters.check_registry(result_views.RESULT_VIEWS)


def test_the_shared_key_table_is_every_adapters_binding_keys():
    """The one table the frontend ACK whitelist is built from
    (resultsSource.ts) and its test reads (resultsSource.s6.test.ts)."""
    table = json.loads(TABLE.read_text())["tabs"]
    assert set(table) == set(displayed_adapters.ADAPTERS)
    for tab, adapter in displayed_adapters.ADAPTERS.items():
        assert sorted(table[tab]) == sorted(adapter.binding_keys), tab


@pytest.mark.parametrize("tab", TABS)
def test_the_served_binding_has_exactly_the_tables_keys(client, solved, tab):
    table = json.loads(TABLE.read_text())["tabs"]
    assert sorted(_get(client, tab).json()["binding"]) == sorted(table[tab])


# ── S8 survivors: the digest's fingerprint, a modes 204, the FMEA read ref ──


@pytest.mark.parametrize("tab", ["summary", "lostload"])
def test_an_input_edited_on_the_same_network_mid_read_is_refused_409(
    client, solved, monkeypatch, tab
):
    # The network object stays; only its input fingerprint moves.
    original = results.get_adequacy

    def read(*args):
        out = original(*args)
        _input_edit(solved)
        return out

    monkeypatch.setattr(results, "get_adequacy", read)
    response = _get(client, tab)
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == f"{tab}_run_changed"


def test_a_modes_204_serves_no_modes_and_the_worksheet(client, solved, monkeypatch):
    _edit_worksheet([MANUAL])
    monkeypatch.setattr(results, "get_fmea_modes", lambda: Response(status_code=204))
    body = _get(client, "fmea").json()
    assert body["data"]["fmea_modes"] is None
    assert body["binding"]["fmea_modes_sha256"] == _sha(None)
    assert (
        body["data"]["worksheet"]["manual_rows"][0]["criticality_eur_per_year"] == 6.0e4
    )


@pytest.mark.parametrize(
    "result",
    [None, [], {"source": "live", "x": 1}, {"per_mode": [], "source": "other"}],
)
def test_the_fmea_read_ref_claims_only_a_modes_payload(result):
    assert displayed_adapters.ADAPTERS["fmea"].read_ref(result) is None


def test_a_payload_of_exactly_the_modes_keys_is_claimed():
    ref = displayed_adapters.ADAPTERS["fmea"].read_ref
    assert ref({"per_mode": [], "source": "live"}) is not None


def test_all_three_summary_gates_unreadable_serve_their_states_never_204(
    client, solved, monkeypatch
):
    for name in ("get_statistics", "get_cost_breakdown"):
        monkeypatch.setattr(results, name, _boom)
    monkeypatch.setattr(results, "get_emissions", lambda _s: _boom())
    response = _get(client, "summary")
    assert response.status_code == 200
    binding = response.json()["binding"]
    for part in ("statistics", "cost_breakdown", "emissions"):
        assert binding[f"{part}_state"] == "unreadable"


@pytest.mark.parametrize("tab", ["summary", "lostload", "fmea"])
def test_a_same_input_copy_swapped_in_mid_read_is_refused_409(
    client, solved, monkeypatch, tab
):
    # GK B (109) R16: study_solve.keep swaps in a copy with the same inputs and
    # source; only the network's identity tells the two apart.
    name = "get_fmea_modes" if tab == "fmea" else "get_adequacy"
    original = getattr(results, name)

    def read(*args):
        out = original(*args)
        solved.network = copy.copy(solved.network)
        return out

    monkeypatch.setattr(results, name, read)
    response = _get(client, tab)
    assert response.status_code == 409
    assert response.json()["detail"]["error_kind"] == f"{tab}_run_changed"
