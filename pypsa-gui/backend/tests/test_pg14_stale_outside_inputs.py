# ruff: noqa: F811  (the `site` fixture is imported on purpose; tests take it by name)
"""Provenance-graph 14, GK S2: a stale run's copy is never paired with a setting edited after its solve.

A reader that serves the solve-time copy (`services/solve_snapshot.py`) also reads that solve's own inputs
from outside the network: the solver config the copy carries, and the backup spec captured with it. Each
test edits one such outside setting after the solve and asserts the figure is the solve-time one.
"""

import pytest

from tests.test_pg13_edit_keeps_run import _all_components_network
from tests.test_pg14_stale_run_snapshot import OUT_OF_DATE, _edit
from tests.test_project_flow import _flow, _kinds, _wait_idle, site  # noqa: F401

CFG_URL = "/api/simulation/solver_config"
ASSET = "/api/results/asset/Generator/g?category=capacity"


def _solve(client, site, name, n):
    project = site(n, name=name)
    assert client.post("/api/simulation/run").status_code == 200
    st = _wait_idle(client)
    assert st["status"] == "completed", st.get("condition")
    assert _kinds(_flow(client, project))["optimisation"] == "fresh"
    return project


def _overnight_priced():
    """`g` priced via `overnight_cost` with no rate of its own: its capex annualises at the config's rate."""
    n = _all_components_network()
    n.generators.loc["g", ["overnight_cost", "lifetime", "p_nom_max"]] = [
        1e3,
        20.0,
        500.0,
    ]
    n.generators.loc["g", "p_nom_extendable"] = True
    return n


def test_an_asset_capex_reads_its_solve_time_discount_rate(client, site):
    """GK S2 probe: solve, edit the network (the run is stale) and set `discount_rate` to 0.42, GET the
    asset: the capex is still the solve's."""
    _solve(client, site, "pg14_asset_rate", _overnight_priced())
    before = client.get(ASSET).json()["scalars"]["capex_annual"]
    assert before is not None and before > 0
    rate = client.get(CFG_URL).json()["discount_rate"]
    assert rate != 0.42
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    assert client.put(CFG_URL, json={"discount_rate": 0.42}).status_code == 200
    after = client.get(ASSET)
    assert after.headers.get("x-results-state") == OUT_OF_DATE
    assert after.json()["scalars"]["capex_annual"] == pytest.approx(before, rel=1e-12)


def _backup_spec(monkeypatch, spec):
    """The project's saved DC backup spec, as the reserves read it from the project folder: ``spec`` holds
    its floors (MWh per storage) and its headroom (h), and a test edits it in place."""
    from types import SimpleNamespace

    from services.adequacy import dc_backup
    from services.solver import reserve_products as RP

    monkeypatch.setattr(
        RP,
        "derive_backup",
        lambda n, project_dir, attested=(): (dict(spec["floors"]), frozenset()),
    )
    monkeypatch.setattr(
        dc_backup,
        "project_spec",
        lambda project_dir, tpl: (
            "eh_datacenter",
            SimpleNamespace(
                backup=SimpleNamespace(reserve_headroom_h=spec["headroom_h"])
            ),
            None,
        ),
    )


# Readers that price the reserve lines on the backup floors (`reserve_products.project_backup`).
BACKUP_READERS = ["reserves", "billing", "value_flows"]


def test_the_reserves_read_their_solve_time_backup_spec(
    client, site, bound_ctx, monkeypatch
):
    """The backup floors and headroom live in the project's DC spec, outside the network: a spec edit after
    the solve never moves a stale run's reserve view."""
    import dataclasses

    import routers.results as R
    from tests.test_reserve_products import _bind, _product

    spec = {"floors": {"su": 5.0}, "headroom_h": 1.0}
    _backup_spec(monkeypatch, spec)
    product = _product(storages=["su"])
    n = _all_components_network()
    n.storage_units.loc["su", "cyclic_state_of_charge"] = True
    _bind(n, [product], {product.id: 10.0})
    project = site(n, name="pg14_reserves")
    with bound_ctx(client):
        R._state["solver_config"] = dataclasses.replace(
            R._state["solver_config"],
            commercial={
                "poc_link": "bc",
                "reserve_products": [product.model_dump(mode="json")],
            },
        )
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    st = _wait_idle(client)
    assert st["status"] == "completed", st.get("condition")
    assert _kinds(_flow(client, project))["optimisation"] == "fresh"
    before = {r: client.get(f"/api/results/{r}") for r in BACKUP_READERS}
    assert before["reserves"].status_code == 200, before["reserves"].status_code
    assert before["reserves"].json()["storages"][0]["floor_mwh"] == 5.0
    _edit(client, "generators", "g", "marginal_cost", 25.0)
    spec.update(floors={"su": 9.0}, headroom_h=3.0)
    for reader, b in before.items():
        a = client.get(f"/api/results/{reader}")
        assert a.status_code == b.status_code, (reader, b.status_code, a.status_code)
        if b.status_code == 200:
            assert a.headers.get("x-results-state") == OUT_OF_DATE, reader
            assert a.json() == b.json(), reader
