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


def _nolock():
    import contextlib

    return contextlib.nullcontext()


def _payload(n, voll=VOLL, sweep=None):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_fmeca_payload(
            n, SimpleNamespace(voll=voll), sweep_record=sweep, get_lock=_nolock
        )


def _sheet_rows(blob: bytes) -> list[dict]:
    ws = load_workbook(io.BytesIO(blob))["FMECA"]
    values = list(ws.iter_rows(values_only=True))
    labels = [label for _key, label in fmeca.COLUMNS]
    assert list(values[0]) == labels
    return [dict(zip(labels, v)) for v in values[1:]]


def _expected(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        out.append(
            {
                label: (NOT_ESTABLISHED if r.get(key) is None else r.get(key))
                for key, label in fmeca.COLUMNS
            }
        )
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


def test_sweep_class_b_criticality_is_attached(dc_network):
    sweep = {
        "status": "done",
        "rows": [
            {"failure_mode": {"failure_class": "B", "name": "site_transformer",
                              "criticality_eur_per_year": 123.0}},
            {"failure_mode": {"failure_class": "C", "name": "grid_import",
                              "criticality_eur_per_year": 9.0}},
            {"failure_mode": None},
        ],
    }
    by = {r["name"]: r for r in _payload(dc_network, sweep=sweep)["rows"]}
    assert by["site_transformer"]["sweep_criticality_eur_per_year"] == 123.0
    assert by["grid_import"]["sweep_criticality_eur_per_year"] is None
    running = {**sweep, "status": "running"}
    by = {r["name"]: r for r in _payload(dc_network, sweep=running)["rows"]}
    assert by["site_transformer"]["sweep_criticality_eur_per_year"] is None


def test_workbook_holds_the_payload_rows_in_order(dc_network):
    p = _payload(dc_network)
    _assert_same(_sheet_rows(fmeca_workbook(p)), _expected(p["rows"]))
    unpriced = _payload(dc_network, voll=0.0)
    got = _sheet_rows(fmeca_workbook(unpriced))
    _assert_same(got, _expected(unpriced["rows"]))
    assert all(r["Criticality €/yr"] == NOT_ESTABLISHED for r in got)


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


def test_results_workbook_fmea_sheet_carries_the_fmeca_rows(install_network, dc_network):
    from services import results_workbook as RW
    from services.pypsa_service import PyPSAService
    from services.solver_service import SolverConfig

    n = dc_network.copy()
    install_network(n)
    cfg = SolverConfig(voll=VOLL)
    PyPSAService.get_solver_state().update({"status": "completed", "solver_config": cfg})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        blob = RW.build_results_workbook(RW.WorkbookInputs(
            network=n, cfg=cfg, lost_load=None, result_df=lambda *a, **k: None,
            views=["fmea"], project="Base", solved_settings=lambda: None,
            project_id="base"))
    ws = load_workbook(io.BytesIO(blob))["FMEA"]
    cells = [c for row in ws.iter_rows(values_only=True) for c in row if c is not None]
    for _key, label in fmeca.COLUMNS:
        assert label in cells
    want = [r["name"] for r in _payload(n)["rows"]]
    names = [c for c in cells if c in set(want)]
    # The FMECA table lists each element once, in the route's order (the
    # failure-mode table above it may name generators too).
    assert names[-len(want):] == want
