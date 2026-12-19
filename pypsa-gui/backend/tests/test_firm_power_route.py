"""DC study chain 20, follow-up (a): GET /api/results/firm_power and the intent row's firm-power facts.

The fixture is `test_firm_power._small` solved through the app's solve (`_run`), with the CCGT allowed to
60 MW and the fuel cell rated 25 MW and left unbuilt. Every figure of the period then differs: peak 50,
firm 20 fixed + 60 CCGT = 80, assumed loss 25 (the unbuilt fuel cell), built loss 20 (one CCGT module),
forced by unbuilt 25 - 20 = 5, margin 80 - 20 - 50 = 10. The cost split (horizon 2 h of 8760): CCGT capex
50 000 x 60 x 2/8760, CCGT opex 40 EUR/MWh x (30 + 50) MWh = 3200, nothing else costs.
"""

from __future__ import annotations

import copy
import json

import pandas as pd
import pypsa
import pytest

from services.solver import firm_power as F
from services.solver import firm_power_view as V
from services.solve_snapshot import _copy
from services.solver_service import SolverConfig
from tests.conftest import install_network_into_backend
from tests.test_firm_power import _run, _small

ON = dict(firm_power_k=1, firm_power_unit_mw={"fuel_cell_new": 25.0})

PERIOD = {
    "period": "ALL",
    "k": 1,
    "peak_mw": 50.0,
    "solved_firm_mw": 80.0,
    "loss_assumed_mw": 25.0,
    "loss_built_mw": 20.0,
    "forced_by_unbuilt_mw": 5.0,
    "margin_after_trip_mw": 10.0,
    "unknown": [],
    "built_units_basis": F.BUILT_UNITS_BASIS,
}
CCGT_CAPEX = 50_000.0 * 60.0 * 2.0 / 8760.0
OBJECTIVE = CCGT_CAPEX + 3200.0


def _site() -> pypsa.Network:
    n = _small()
    n.generators.at["fuel_cell_new", "p_nom_mod"] = 0.0
    n.generators.at["fuel_cell_new", "p_nom_max"] = 25.0
    n.generators.at["ccgt_new", "p_nom_max"] = 60.0
    return n


def _solved(**kw) -> tuple[pypsa.Network, SolverConfig]:
    cfg = SolverConfig(**kw)
    return _run(_site(), cfg), cfg


def _serve(n, cfg):
    import routers.simulation as sim_router

    install_network_into_backend(n)
    sim_router._state["solver_config"] = cfg


@pytest.fixture(scope="module")
def solved():
    return _solved(**ON)


# ── the view ──────────────────────────────────────────────────────────────────


def test_each_period_reads_its_solved_figures(solved):
    n, cfg = solved
    out = V.read(n, cfg)
    assert out["on"] is True and out["reason"] is None
    assert out["periods"] == [PERIOD]
    assert (
        out["k_setting"],
        out["availability_target"],
        out["bess_duration_h"],
        out["starts_full"],
    ) == (1, None, None, True)


def test_the_cost_split_closes_on_the_objective_with_its_hand_values(solved):
    n, cfg = solved
    split = V.read(n, cfg)["cost_split"]
    rows = {r["name"]: r for r in split["rows"]}
    assert rows["ccgt_new"]["capex_eur"] == pytest.approx(CCGT_CAPEX, rel=1e-12)
    assert rows["ccgt_new"]["opex_eur"] == pytest.approx(3200.0, rel=1e-9)
    assert rows["fuel_cell_new"]["total_eur"] == 0.0
    assert split["residual"] == {"objective_constant": 0.0, "unexplained": 0.0}
    assert split["objective"] == pytest.approx(OBJECTIVE, rel=1e-9)
    assert (
        split["total_eur"]
        + split["residual"]["objective_constant"]
        + split["residual"]["unexplained"]
        == (split["objective"])
    )
    assert set(split["by_carrier"]) == {"gas", "load_shedding"}


def test_a_record_whose_solve_never_finished_reads_its_figures_unknown(solved):
    n, cfg = solved
    m = _copy(n)
    rec = copy.deepcopy(n.meta[F.META_KEY])
    for per in rec["periods"].values():
        for key in (
            "solved_firm_mw",
            "loss_built_mw",
            "forced_by_unbuilt_mw",
            "margin_after_trip_mw",
        ):
            per.pop(key)
    for per in rec["periods"].values():
        per.pop("built_units_basis")
    m.meta[F.META_KEY] = rec
    assert V.read(m, cfg)["periods"] == [
        {
            **PERIOD,
            "solved_firm_mw": None,
            "loss_built_mw": None,
            "forced_by_unbuilt_mw": None,
            "margin_after_trip_mw": None,
            "unknown": [
                "solved_firm_mw",
                "loss_built_mw",
                "forced_by_unbuilt_mw",
                "margin_after_trip_mw",
            ],
            "built_units_basis": None,
        }
    ]


def test_a_copy_and_a_saved_copy_read_the_same_figures(solved, tmp_path):
    # The kept copy of a solve is `solve_snapshot._copy` (the held study's is the same `network.copy()`), and
    # both are saved and reopened as netcdf.
    n, cfg = solved
    path = tmp_path / "n.nc"
    _copy(n).export_to_netcdf(path)
    for m in (_copy(n), pypsa.Network(path)):
        out = V.read(m, cfg)
        assert (out["on"], out["periods"]) == (True, [PERIOD])


def test_a_copy_that_lost_the_record_reads_unknown_not_off(solved):
    n, cfg = solved
    m = _copy(n)
    m.meta.pop(F.META_KEY)
    out = V.read(m, cfg)
    assert (out["on"], out["reason"], out["periods"]) == (None, "record_missing", None)


def test_a_run_with_the_rule_off_reads_off_and_still_splits_the_cost():
    n, cfg = _solved()
    out = V.read(n, cfg)
    assert (out["on"], out["reason"], out["periods"]) == (False, None, None)
    assert "rows" in out["cost_split"]


def test_a_rule_off_solve_after_a_rule_on_solve_reads_off():
    n, cfg = _solved(**ON)
    off = SolverConfig()
    _run(n, off)
    assert F.META_KEY not in n.meta
    assert V.read(n, off)["on"] is False


def test_a_multi_period_network_is_refused_by_code():
    n = _site()
    n.set_snapshots(pd.MultiIndex.from_product([[2030], n.snapshots]))
    split = V.read(n, SolverConfig())["cost_split"]
    assert split == {
        "refused": "the cost split reads single-period networks; this one has investment periods",
        "code": "cost_split_multi_period",
        "error_kind": "cost_split_multi_period",
    }


def test_an_unsolved_network_is_refused_by_its_own_code():
    split = V.read(_site(), SolverConfig())["cost_split"]
    assert (split["code"], split["error_kind"]) == (
        "cost_split_refused",
        "cost_split_refused",
    )
    assert split["refused"] == "the cost split needs a solved network (no objective)"


# ── the route ─────────────────────────────────────────────────────────────────


def test_the_route_serves_the_view_and_never_solves(client, monkeypatch, solved):
    n, cfg = solved
    _serve(n, cfg)
    from pypsa.optimization.optimize import OptimizationAccessor

    monkeypatch.setattr(
        OptimizationAccessor,
        "__call__",
        lambda *a, **k: pytest.fail("the route solved"),
    )
    r = client.get("/api/results/firm_power")
    assert r.status_code == 200, r.text
    assert r.json() == json.loads(json.dumps(V.read(n, cfg)))
    assert r.json()["periods"] == [PERIOD]


def test_the_route_writes_nothing_on_the_network(client, solved):
    n, cfg = solved
    _serve(n, cfg)
    before = copy.deepcopy(n.meta)
    tables = {
        c: getattr(n, c).copy(deep=True)
        for c in ("generators", "storage_units", "links", "stores")
    }
    a = client.get("/api/results/firm_power").json()
    b = client.get("/api/results/firm_power").json()
    assert a == b
    assert n.meta == before
    for c, df in tables.items():
        pd.testing.assert_frame_equal(getattr(n, c), df)


def test_the_route_reports_the_solves_k_not_an_edited_setting(client, solved):
    n, cfg = solved
    _serve(n, cfg)
    import routers.simulation as sim_router

    sim_router._state["solver_config"] = SolverConfig(
        firm_power_k=2, firm_power_unit_mw={"fuel_cell_new": 25.0}
    )
    # The live network still serves (its dispatch is ready); the settings shown are the ones its solve
    # recorded on n.meta, not the edited k. The cost split prices with ResultsRun.cfg, as every results route.
    r = client.get("/api/results/firm_power")
    assert r.status_code == 200, r.text
    assert r.json()["k_setting"] == 1
    assert r.json()["periods"] == [PERIOD]


def _not_live(monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_dispatch_ready", lambda n: False)


def test_the_route_serves_the_kept_copy_of_an_out_of_date_run(
    client, monkeypatch, solved
):
    from services import solve_snapshot

    n, cfg = solved
    install_network_into_backend(_site())
    snap = _copy(n)
    snap.meta[solve_snapshot.CFG_KEY] = json.dumps(
        __import__("dataclasses").asdict(cfg), default=str
    )
    snap.meta[solve_snapshot.BACKUP_KEY] = json.dumps(solve_snapshot._backup(n, cfg))
    _not_live(monkeypatch)
    monkeypatch.setattr(solve_snapshot, "for_stale_run", lambda live: snap)
    r = client.get("/api/results/firm_power")
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Results-State") == "out_of_date"
    assert (r.json()["on"], r.json()["k_setting"], r.json()["periods"]) == (
        True,
        1,
        [PERIOD],
    )


def test_the_route_serves_the_finished_studys_solve(client, monkeypatch, solved):
    from services import solve_snapshot, study_solve

    n, cfg = solved
    install_network_into_backend(_site())
    _not_live(monkeypatch)
    monkeypatch.setattr(solve_snapshot, "for_stale_run", lambda live: None)
    monkeypatch.setattr(
        study_solve,
        "fallback",
        lambda *a: {"network": _copy(n), "state": {}, "cfg": cfg},
    )
    r = client.get("/api/results/firm_power")
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Results-Source") == "study"
    assert (r.json()["on"], r.json()["k_setting"], r.json()["periods"]) == (
        True,
        1,
        [PERIOD],
    )


def test_the_route_is_204_with_nothing_solved(client):
    install_network_into_backend(_site())
    assert client.get("/api/results/firm_power").status_code == 204


def test_the_route_is_409_while_a_solve_runs(client, monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_solver_in_flight", lambda: True)
    r = client.get("/api/results/firm_power")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "solver_in_flight"


def test_the_route_is_409_while_a_write_runs(client, monkeypatch):
    from services.network_read import NetworkBusy

    def busy(ctx, fn):
        raise NetworkBusy()

    monkeypatch.setattr("services.network_read.ctx_read", busy)
    r = client.get("/api/results/firm_power")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "network_busy"


def test_any_other_failure_is_not_swallowed(client, monkeypatch, solved):
    n, cfg = solved
    _serve(n, cfg)

    def boom(*a, **k):
        raise KeyError("x")

    monkeypatch.setattr(F, "cost_split", boom)
    with pytest.raises(KeyError):
        client.get("/api/results/firm_power")


def test_the_route_is_get_only(client):
    assert client.post("/api/results/firm_power").status_code == 405


# ── the intent row ────────────────────────────────────────────────────────────


def _row(result):
    from services.compare.intent_table import build_row
    from models.design_intent import DesignIntentSpec

    return build_row(
        DesignIntentSpec(intent="B"),
        {"status": "converged", "final": {}, **result},
        10.0,
        None,
    )


def test_the_intent_row_carries_the_loops_firm_power_facts():
    facts = {
        "ram": None,
        "periods": {
            "ALL": {
                "k": 1,
                "loss_assumed_mw": 25.0,
                "loss_built_mw": 20.0,
                "forced_by_unbuilt_mw": 5.0,
                "solved_firm_mw": 80.0,
                "margin_after_trip_mw": 10.0,
            }
        },
    }
    assert _row({"firm_power": facts})["firm_power"] == facts


def test_a_row_without_facts_keeps_its_keys():
    # The pick record (`chosen_sheet.choose`) writes the row to disk: a row without facts keeps master's bytes.
    assert "firm_power" not in _row({})
    assert "firm_power" not in _row({"firm_power": None})
