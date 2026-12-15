"""The FMECA worksheet's routes (issue 16): JSON and xlsx carry the same rows."""

from __future__ import annotations

import io
import warnings
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from services.adequacy import fmeca, rbd
from services.adequacy.fmea_sweep_runner import build_fmeca_payload, fmeca_workbook
from services.finance.export_xlsx import NOT_ESTABLISHED

VOLL = 10000.0


@pytest.fixture(scope="module")
def dc_network():
    from project_templates import eh_templates as T

    return T.BUILDERS["eh_datacenter"]()


def _payload(n, voll=VOLL, sweep=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_fmeca_payload(n, SimpleNamespace(voll=voll), sweep_record=sweep)


def _sheet_rows(blob: bytes) -> list[dict]:
    ws = load_workbook(io.BytesIO(blob))["FMECA"]
    values = list(ws.iter_rows(values_only=True))
    labels = [label for _key, label in fmeca.COLUMNS]
    # Row 1 is the basis note (GK A F4), row 2 the header.
    assert str(values[0][0]).startswith(
        "Criticality (€ per year) is an annualised upper bound"
    )
    assert list(values[1]) == labels
    return [dict(zip(labels, v)) for v in values[2:]]


def _cell(v):
    if v is None:
        return NOT_ESTABLISHED
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return v


def _expected(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        out.append({label: _cell(r.get(key)) for key, label in fmeca.COLUMNS})
    return out


def _assert_same(got: list[dict], want: list[dict]) -> None:
    """Row for row, cell for cell; Excel keeps 15 significant digits."""
    assert len(got) == len(want)
    for g, w in zip(got, want):
        assert g.keys() == w.keys()
        for k in g:
            if isinstance(w[k], float):
                assert g[k] == pytest.approx(w[k], rel=1e-12), k
            else:
                assert g[k] == w[k], k


def test_template_spofs_are_its_order_one_cut_sets(dc_network):
    p = _payload(dc_network)
    model = rbd.template_rbd(dc_network)
    order_one = {
        next(iter(s)) for s in fmeca.minimal_cut_sets(model.root) if len(s) == 1
    }
    assert order_one  # the template has single points of failure
    assert set(p["spofs"]) == order_one
    assert {r["name"] for r in p["rows"] if r["spof"]} == order_one
    for r in p["rows"]:
        assert (r["recommendation"] is not None) == r["spof"]
    crit = [r["criticality_eur_per_year"] for r in p["rows"]]
    assert crit == sorted(crit, reverse=True)


def test_template_roles_come_from_the_network(dc_network):
    by = {r["name"]: r for r in _payload(dc_network)["rows"]}
    gens = [g for g in dc_network.generators.index if g in by]
    assert gens and all(by[g]["role"] == fmeca.ROLE_GENERATION for g in gens)
    links = [lk for lk in dc_network.links.index if lk in by]
    assert links and all(by[lk]["role"] == fmeca.ROLE_BRANCH for lk in links)
    protection = [r for r in by.values() if r["role"] == fmeca.ROLE_PROTECTION]
    assert protection and all("fail" in r["name"].lower() for r in protection)


def test_no_voll_prices_nothing(dc_network):
    p = _payload(dc_network, voll=0.0)
    assert p["voll_eur_per_mwh"] is None
    assert p["assumptions"]
    assert all(r["criticality_eur_per_year"] is None for r in p["rows"])


def _sweep(revision):
    return {
        "status": "done",
        "network_revision": revision,
        "rows": [
            {
                "failure_mode": {
                    "failure_class": "B",
                    "name": "site_transformer",
                    "criticality_eur_per_year": 123.0,
                    "criticality_basis": "annualised",
                }
            },
            {
                "failure_mode": {
                    "failure_class": "C",
                    "name": "grid_import",
                    "criticality_eur_per_year": 9.0,
                }
            },
            {"failure_mode": None},
        ],
    }


def test_a_current_sweep_attaches_its_class_b_figure_on_its_own_basis(
    dc_network, monkeypatch
):
    from services import dirty_state

    monkeypatch.setattr(dirty_state, "revision", lambda *a, **k: 7)
    p = _payload(dc_network, sweep=_sweep(7))
    assert p["sweep_reference"] == "current"
    by = {r["name"]: r for r in p["rows"]}
    t = by["site_transformer"]
    assert t["sweep_criticality_eur_per_year"] == 123.0
    assert t["sweep_criticality_basis"] == "per year, measured by the sweep"
    # Never merged: the RBD's own figure stays its own.
    assert t["criticality_eur_per_year"] != 123.0
    assert t["criticality_basis"] == fmeca.CRITICALITY_BASIS
    assert by["grid_import"]["sweep_criticality_eur_per_year"] is None


@pytest.mark.parametrize(
    "record, state",
    [
        (lambda: _sweep(6), "stale"),  # the network was edited since
        (lambda: _sweep(None), "unknown"),  # no captured revision: never current
        (lambda: {**_sweep(7), "status": "running"}, "none"),
        (lambda: None, "none"),
    ],
)
def test_a_sweep_that_is_not_current_gives_no_number(
    dc_network, monkeypatch, record, state
):
    from services import dirty_state

    monkeypatch.setattr(dirty_state, "revision", lambda *a, **k: 7)
    p = _payload(dc_network, sweep=record())
    assert p["sweep_reference"] == state
    assert all(r["sweep_criticality_eur_per_year"] is None for r in p["rows"])


def test_formula_looking_names_are_written_as_text():
    # F7: a name starting with = + - @ is text in the sheet, not a formula.
    names = ["=SUM(A1:A2)", "+1", "-cmd", "@x"]
    rows = [{"name": nm, "spof": True, "criticality_eur_per_year": 1.0} for nm in names]
    ws = load_workbook(io.BytesIO(fmeca_workbook({"rows": rows})))["FMECA"]
    for i, nm in enumerate(names, start=3):
        cell = ws.cell(row=i, column=1)
        assert cell.data_type == "s", (nm, cell.data_type)
        assert str(cell.value).lstrip("'") == nm or nm in str(cell.value)


def test_payload_discloses_the_basis_and_truncation(dc_network):
    p = _payload(dc_network)
    assert p["criticality_basis_text"].startswith("annualised upper bound")
    assert p["max_cut_order"] == fmeca.MAX_ORDER
    assert isinstance(p["truncated"], bool)
    assert p["capped"] is False  # GK A NOT OK 1: a capped walk is named
    about = load_workbook(io.BytesIO(fmeca_workbook(p)))["About"]
    text = " ".join(
        str(c) for row in about.iter_rows(values_only=True) for c in row if c
    )
    assert "annualised upper bound" in text


def test_workbook_holds_the_payload_rows_in_order(dc_network):
    p = _payload(dc_network)
    _assert_same(_sheet_rows(fmeca_workbook(p)), _expected(p["rows"]))
    unpriced = _payload(dc_network, voll=0.0)
    got = _sheet_rows(fmeca_workbook(unpriced))
    _assert_same(got, _expected(unpriced["rows"]))
    assert all(r["Criticality (€ per year)"] == NOT_ESTABLISHED for r in got)


def test_routes_serve_the_same_rows(client, install_network, dc_network):
    install_network(dc_network.copy())
    cfg = client.get("/api/simulation/solver_config").json()
    cfg.update(voll=VOLL)
    assert client.put("/api/simulation/solver_config", json=cfg).status_code == 200
    r = client.get("/api/results/fmeca")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["spofs"] and body["voll_eur_per_mwh"] == VOLL
    x = client.get("/api/results/fmeca.xlsx")
    assert x.status_code == 200, x.text
    assert x.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    _assert_same(_sheet_rows(x.content), _expected(body["rows"]))


def test_route_refuses_a_network_without_a_critical_bus(client, install_network):
    import pandas as pd
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    install_network(n)
    assert client.get("/api/results/fmeca").status_code == 422
    assert client.get("/api/results/fmeca.xlsx").status_code == 422


def test_results_workbook_fmea_sheet_carries_the_fmeca_rows(
    install_network, dc_network
):
    from services import results_workbook as RW
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    n = dc_network.copy()
    install_network(n)
    cfg = SolverConfig(voll=VOLL)
    PyPSAService.get_solver_state().update(
        {"status": "completed", "solver_config": cfg}
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        blob = RW.build_results_workbook(
            RW.WorkbookInputs(
                network=n,
                cfg=cfg,
                lost_load=None,
                result_df=lambda *a, **k: None,
                views=["fmea"],
                project="Base",
                solved_settings=lambda: None,
                project_id="base",
            )
        )
    ws = load_workbook(io.BytesIO(blob))["FMEA"]
    cells = [c for row in ws.iter_rows(values_only=True) for c in row if c is not None]
    for _key, label in fmeca.COLUMNS:
        assert label in cells
    want = [r["name"] for r in _payload(n)["rows"]]
    names = [c for c in cells if c in set(want)]
    # The FMECA table lists each element once, in the route's order (the
    # failure-mode table above it may name generators too).
    assert names[-len(want) :] == want


def test_the_sweep_record_captures_the_network_revision(monkeypatch):
    # F5: the sweep worker stores the edit counter it started on, so the
    # FMECA can tell a current sweep from a stale one.
    import pandas as pd
    import pypsa

    import routers.results as R
    from routers.simulation import _state
    from services import study_state
    from services.adequacy import sweep as SW_MOD
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    monkeypatch.setattr(
        SW_MOD,
        "run_class_b_sweep",
        lambda *a, **k: (
            [],
            {"base_restored": True, "base_restore_status": "ok", "aborted": False},
        ),
    )
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=10.0)
    n.add("Generator", "g", bus="b", p_nom=100.0, marginal_cost=50.0, carrier="gas")
    PyPSAService.set_network(n)
    _state.pop("fmea_sweep", None)
    _state["solver_config"] = SolverConfig(voll=VOLL)
    _state["status"] = "idle"
    assert R.post_fmea_sweep(body=R.FmeaSweepRequest())["status"] == "running"
    _state["fmea_sweep"]["thread"].join(timeout=60)
    rec = _state["fmea_sweep"]
    assert rec["status"] == "done"
    assert isinstance(rec["network_revision"], int)
    assert study_state.edited_since(rec) is False
    _state.pop("fmea_sweep", None)


def test_a_sweep_row_on_another_basis_is_named_not_shown(dc_network, monkeypatch):
    from services import dirty_state

    monkeypatch.setattr(dirty_state, "revision", lambda *a, **k: 7)
    rec = _sweep(7)
    rec["rows"][0]["failure_mode"]["criticality_basis"] = "per_horizon"
    t = {r["name"]: r for r in _payload(dc_network, sweep=rec)["rows"]}[
        "site_transformer"
    ]
    assert t["sweep_criticality_eur_per_year"] is None
    assert t["sweep_criticality_basis"] == "per study horizon, not shown"


def test_route_is_409_while_a_gated_write_runs(
    client, install_network, dc_network, monkeypatch
):
    # F6: the read goes through ctx_read, whose NetworkBusy is the 409.
    from services import network_read

    install_network(dc_network.copy())

    def busy(ctx, fn):
        raise network_read.NetworkBusy()

    monkeypatch.setattr(network_read, "ctx_read", busy)
    for url in ("/api/results/fmeca", "/api/results/fmeca.xlsx"):
        r = client.get(url)
        assert r.status_code == 409, r.text


def test_only_the_rbd_refusal_is_a_422(dc_network, monkeypatch):
    # F6: any other ValueError is a bug, not a refusal.
    from services.adequacy import fmeca as F
    from services.adequacy.fmea_sweep_runner import FmecaRefusal

    def boom(*a, **k):
        raise ValueError("internal")

    monkeypatch.setattr(F, "fmeca_table", boom)
    with pytest.raises(ValueError) as exc:
        _payload(dc_network)
    assert not isinstance(exc.value, FmecaRefusal)


def test_template_truncation_is_pinned(dc_network):
    # The DC template's diagram, as built today: its widest k-of-n is within
    # the order, so nothing is left out and no row reads ">3".
    p = _payload(dc_network)
    assert p["truncated"] is False
    assert all(r["lowest_cut_order"] != f">{fmeca.MAX_ORDER}" for r in p["rows"])


def test_rbd_route_serves_the_template_table(client, install_network, dc_network):
    install_network(dc_network.copy())
    r = client.get("/api/results/rbd")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] and body["rows"][0]["depth"] == 0
    assert body["critical_bus"]
    assert body["rows"] == rbd.rbd_table(rbd.template_rbd(dc_network))


def test_rbd_route_refuses_like_the_fmeca(client, install_network):
    import pandas as pd
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=1.0)
    install_network(n)
    a = client.get("/api/results/rbd")
    b = client.get("/api/results/fmeca")
    assert a.status_code == b.status_code == 422
    assert a.json() == b.json()
