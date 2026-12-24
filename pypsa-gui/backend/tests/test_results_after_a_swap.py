# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""What the results routes answer after an undo, an import and a clustering, and for dispatch
whose solve settings nothing recorded."""

from __future__ import annotations

import io

import pandas as pd
import pypsa
import pytest

from services import chat_tools, study_solve
from tests.test_eh_study_record_survives_reactivation import _drop_resident
from tests.test_results_workbook_views import _network
from tests.test_study_solve_fallback import _sink, _unsolved

NOT_KEPT = (
    "The settings of this network's last solve are not known. "
    "Run the solve again to see this result."
)
RESERVE_OFF = "the operating reserve was off for this solve"
UNKNOWN = {"fraction": None, "served_mwh": None, "renewable_mwh": None}


def _solved(load: float = 10.0) -> pypsa.Network:
    """Half the load from solar, half from gas; no VOLL, no target, no margin."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Carrier", ["AC", "gas", "solar"], co2_emissions=[0.0, 0.2, 0.0])
    n.add("Bus", "b", carrier="AC", country="DE", x=8.0, y=50.0)
    n.add("Load", "l", bus="b", p_set=load)
    n.add("Generator", "g", bus="b", carrier="gas", p_nom=40, marginal_cost=50.0)
    n.add("Generator", "s", bus="b", carrier="solar", p_nom=load / 2)
    n.optimize(solver_name="highs")
    return n


def _project(client, install_network, n, name: str) -> None:
    install_network(n)
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text


def _get(client, route: str):
    r = client.get(f"/api/results/{route}")
    assert r.status_code in (200, 204), (route, r.text)
    return r.json() if r.status_code == 200 else 204


def _card(client, monkeypatch) -> tuple:
    """The headline strip's unserved-energy card, for a project kind that has one."""
    from routers import results as R

    monkeypatch.setattr(R, "_workbook_template", lambda: {"id": "eh_x"})
    cards = {c["id"]: c for c in _get(client, "headline_kpis")["cards"]}
    card = cards["unserved_energy"]
    return card["state"], card["value"], card["reason"]


def _energy_served(client):
    """The workbook Overview's "Energy served" value in GWh."""
    from openpyxl import load_workbook

    r = client.get("/api/results/workbook.xlsx", params={"stored": True})
    if r.status_code != 200:
        return r.status_code
    rows = load_workbook(io.BytesIO(r.content))["Overview"].iter_rows(values_only=True)
    row = next(row for row in rows if "Energy served" in row)
    return next((v for v in row if isinstance(v, (int, float))), row)


def _status(client) -> tuple:
    body = client.get("/api/simulation/status").json()
    return body["dispatch"], body["status"], body["solve_settings_kept"]


def _import(client, n, tmp_path) -> None:
    path = tmp_path / "file.nc"
    n.export_to_netcdf(path)
    files = {"file": ("file.nc", path.read_bytes())}
    r = client.post("/api/io/import/netcdf", files=files)
    assert r.status_code == 200, r.text


def _assert_settings_unknown(client, monkeypatch, bound_ctx) -> None:
    """Every table that depends on the solve's settings says so: never 0, never "solved without"."""
    from services.results.headline_kpis import SETTINGS_NOT_KEPT

    assert _status(client) == ("fresh", "idle", False)
    for route in ("lost_load", "adequacy", "reserve_margin"):
        assert _get(client, route) == 204, route
    with bound_ctx(client):
        assert chat_tools.get_results("lost_load")["message"] == NOT_KEPT
    for kind in ("adequacy", "reserve_margin"):
        with bound_ctx(client):
            said = chat_tools.get_adequacy_results(kind)["message"]
        assert said == NOT_KEPT, kind
    fraction = _get(client, "renewable_fraction")
    assert {k: fraction[k] for k in UNKNOWN} == UNKNOWN
    assert fraction["reason"] == NOT_KEPT
    assert fraction["per_period"]
    for row in fraction["per_period"]:
        assert {k: row[k] for k in UNKNOWN} == UNKNOWN
    reserve = _get(client, "operating_reserve")
    assert reserve["shares"] is None and reserve["reason"] == NOT_KEPT
    assert _card(client, monkeypatch) == ("unavailable", None, SETTINGS_NOT_KEPT)
    assert _get(client, "ac_pf/status") == {"available": False}
    assert _get(client, "eh_study") == 204
    assert _energy_served(client) == ("Energy served", None, "GWh", NOT_KEPT)


# ── the three states of a network that holds dispatch without settings ────


def test_dispatch_from_an_import_says_its_settings_are_unknown(
    client, install_network, session_state, tmp_projects_dir, monkeypatch, bound_ctx
):
    _project(client, install_network, _solved(), "idle")
    session_state(client)["status"] = "idle"
    _assert_settings_unknown(client, monkeypatch, bound_ctx)


@pytest.mark.parametrize(
    ("status", "lost_load", "standard"),
    [("completed", False, False), ("failed", 204, 204)],
)
def test_a_loaded_old_project_and_a_failed_solve_answer_as_before(
    client,
    install_network,
    session_state,
    tmp_projects_dir,
    monkeypatch,
    registry_key_for,
    status,
    lost_load,
    standard,
):
    from services.results.headline_kpis import NOT_MODELLED_LOST_LOAD

    _project(client, install_network, _solved(), "old")
    if status == "failed":
        session_state(client)["status"] = status
    else:
        _drop_resident(registry_key_for, "old")
        assert client.get("/api/projects/old").status_code == 200
    assert _status(client) == ("fresh", status, True)
    assert _energy_served(client) == 0.03
    got = _get(client, "lost_load")
    assert (got if got == 204 else got["voll_applied"]) == lost_load
    for route in ("adequacy", "reserve_margin"):
        got = _get(client, route)
        assert (got if got == 204 else got["configured"]) == standard, route
    fraction = _get(client, "renewable_fraction")
    assert fraction["fraction"] == pytest.approx(0.5) and fraction["reason"] is None
    assert fraction["served_mwh"] == pytest.approx(30.0)
    assert _get(client, "operating_reserve")["reason"] == RESERVE_OFF
    assert _card(client, monkeypatch) == ("not_modelled", None, NOT_MODELLED_LOST_LOAD)


# ── import, then undo, on a solved project ────────────────────────────────


def _solved_project(client, install_network, session_state, name: str) -> None:
    n = _solved()
    _project(client, install_network, n, name)
    capture = {
        "lost_load_t": pd.DataFrame({"b": [0.0, 1.0, 0.0]}, index=n.snapshots),
        "lost_load_total_mwh": 1.0,
        "lost_load_cost_eur": 3000.0,
        "voll_eur_per_mwh": 3000.0,
    }
    session_state(client).update(
        status="completed",
        last_lost_load=capture,
        last_solve_settings={"voll_eur_per_mwh": 3000.0, "ens_target_applied": True},
        adequacy_report={"target": {"system": {"achieved_ens_mwh": 1.0}}},
        last_reserve_margin={"margin": 0.1, "by_period": []},
    )


def test_an_undone_import_says_the_result_tables_are_unknown(
    client,
    install_network,
    session_state,
    tmp_projects_dir,
    tmp_path,
    monkeypatch,
    bound_ctx,
):
    _solved_project(client, install_network, session_state, "undone")
    assert _get(client, "lost_load")["total_mwh"] == 1.0
    own = _get(client, "cost_breakdown")["opex"]
    _import(client, _solved(20.0), tmp_path)
    _assert_settings_unknown(client, monkeypatch, bound_ctx)
    assert _get(client, "cost_breakdown")["opex"] == pytest.approx(2 * own)

    assert client.post("/api/network/undo").json()["undone"] is True
    assert _get(client, "cost_breakdown")["opex"] == pytest.approx(own)
    _assert_settings_unknown(client, monkeypatch, bound_ctx)


ROUTES = (
    "lost_load",
    "adequacy",
    "reserve_margin",
    "renewable_fraction",
    "operating_reserve",
    "headline_kpis",
    "cost_breakdown",
    "loads",
    "emissions",
    "objective_decomposition",
    "ac_pf/status",
    "eh_study",
)


def test_a_solved_file_reads_the_same_over_a_solved_project_and_a_blank_draft(
    client, install_network, session_state, tmp_projects_dir, tmp_path
):
    def answers() -> dict:
        got = {r: _get(client, r) for r in ROUTES}
        return {**got, "status": client.get("/api/simulation/status").json()}

    n = _solved(20.0)
    _solved_project(client, install_network, session_state, "over")
    _import(client, n, tmp_path)
    over = answers()
    assert client.post("/api/network/reset").status_code == 200
    _import(client, n, tmp_path)
    blank = answers()
    assert over == blank
    assert over["cost_breakdown"] != 204 and over["status"]["dispatch"] == "fresh"


# ── a finished study: undo keeps its solve, an import and a clustering drop it ──


@pytest.fixture
def studied(client, install_network, session_state, tmp_projects_dir):
    """A saved project with no dispatch of its own and a finished study's solve."""
    solved = _network()
    solved.buses["country"] = "DE"  # the clustering groups by it
    _project(client, install_network, _unsolved(solved), "studied")
    info = client.get("/api/network/undo/info").json()
    state = session_state(client)
    state["eh_study"] = {
        "status": "done",
        "started_at": 1700000000.5,
        "network_revision": info["network_revision"],
    }
    study_solve.keep(state, solved, None, _sink(solved, 222.0))
    assert _source(client) == "study"
    return state[study_solve.KEY]


def _source(client) -> str | None:
    r = client.get("/api/results/loads")
    return r.headers.get(study_solve.SOURCE_HEADER)


def _edit_a_bus(client) -> None:
    bus = client.get("/api/network/buses").json()[0]
    r = client.put(f"/api/network/buses/{bus['name']}", json={**bus, "x": 0.5})
    assert r.status_code == 200, r.text


def _assert_unsolved(client, state) -> None:
    assert state[study_solve.KEY] is None and state["eh_study"] is None
    status = client.get("/api/simulation/status").json()
    assert (status["dispatch"], status["objective"]) == ("none", None)
    r = client.get("/api/results/loads")
    assert r.status_code == 204
    assert study_solve.SOURCE_HEADER not in r.headers


def test_an_undo_keeps_the_held_solve(client, studied, session_state):
    """An edit and its undo count as an edit (LC40-COUNTER-1), so the solve reads as out of
    date after them; it is still the study's own, not gone."""
    _edit_a_bus(client)
    assert client.post("/api/network/undo").json()["undone"] is True
    state = session_state(client)
    assert state[study_solve.KEY] is studied
    r = client.get("/api/results/loads")
    assert (r.status_code, r.headers.get("X-Results-State")) == (204, "out_of_date")
    # The record and its solve still belong together: at the study's revision it is served.
    state["eh_study"]["network_revision"] = client.get("/api/network/undo/info").json()[
        "network_revision"
    ]
    assert _source(client) == "study"


def test_an_import_into_the_open_draft_drops_the_held_solve(
    client, studied, session_state, tmp_path
):
    _import(client, _unsolved(_network(1.5)), tmp_path)
    _assert_unsolved(client, session_state(client))


def test_a_clustering_drops_the_held_solve(client, studied, session_state):
    r = client.post(
        "/api/network/cluster",
        json={"mode": "zone"},
    )
    assert r.status_code == 200, r.text
    _assert_unsolved(client, session_state(client))


@pytest.mark.parametrize(
    ("state", "unknown"),
    [
        ({"status": "idle", "last_solve_settings": None}, True),
        (
            {"status": "idle", "last_solve_settings": {"voll_eur_per_mwh": 3000.0}},
            False,
        ),
        ({"status": "completed", "last_solve_settings": None}, False),
    ],
)
def test_only_an_idle_state_without_settings_reads_as_unknown(state, unknown):
    from routers.simulation import settings_not_kept

    assert settings_not_kept(state) is unknown


def test_a_network_without_dispatch_keeps_the_ordinary_answer(
    client, tmp_path, bound_ctx
):
    _import(client, _unsolved(_network(1.5)), tmp_path)
    assert _status(client) == ("none", "idle", True)
    with bound_ctx(client):
        said = chat_tools.get_results("lost_load")["message"]
    assert said and said != NOT_KEPT


def test_only_a_table_that_needs_the_settings_names_them(client, tmp_path, bound_ctx):
    _import(client, _solved(), tmp_path)
    with bound_ctx(client):
        assert chat_tools._settings_unknown_message("lost_load") == NOT_KEPT
        assert chat_tools._settings_unknown_message("prices") is None


def test_a_served_solve_with_known_settings_is_not_called_unknown(
    client, install_network, session_state, bound_ctx
):
    from routers.results import served_settings_unknown

    _solved_project(client, install_network, session_state, "Known settings")
    assert _status(client)[0] == "fresh"
    with bound_ctx(client):
        assert served_settings_unknown() is False
