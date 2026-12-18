# ruff: noqa: F811  (the `site` fixture is imported on purpose; tests take it by name)
"""guided-results 18: the headline's hydrogen cards read lcoh from the same run as
`GET /results/lcoh` (its cfg, result frames and price limit), never the live config.

A run made out of date by an edit is served from its solve-time copy (provenance-graph 14):
the copy's own config, labelled `X-Results-State: out_of_date`. Here the live config's
discount rate and the electrolyser's overnight cost both move after the solve, so a read of
either from the live side would change the figure.
"""

import pandas as pd
import pypsa
import pytest

from routers import results as results_router
from services.results.lcoh import MWH_PER_KG_H2, compute_lcoh
from tests.test_project_flow import _flow, _kinds, _wait_idle, site  # noqa: F401

OUT_OF_DATE = "out_of_date"


def _hydrogen_site() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(3))
    n.add("Bus", "el", carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add(
        "Generator",
        "g",
        bus="el",
        carrier="gas",
        p_nom=100.0,
        marginal_cost=[20.0, 30.0, 40.0],
    )
    n.add("Load", "l", bus="el", p_set=10.0)
    # An overnight cost with no capital cost: the annuity reads the config's discount rate.
    n.add(
        "Link",
        "electrolyser",
        bus0="el",
        bus1="h2",
        carrier="H2 Electrolysis",
        efficiency=0.7,
        p_nom_extendable=True,
        p_nom_max=50.0,
        capital_cost=0.0,
        overnight_cost=600_000.0,
        lifetime=20.0,
    )
    n.add("Load", "h2 demand", bus="h2", p_set=5.0)
    return n


def _read(client):
    h = client.get("/api/results/headline_kpis")
    lcoh = client.get("/api/results/lcoh")
    assert h.status_code == 200 and lcoh.status_code == 200, (
        h.status_code,
        lcoh.status_code,
    )
    cards = {c["id"]: c for c in h.json()["cards"]}
    return (
        cards,
        lcoh.json()["total"],
        h.headers.get("x-results-state"),
        lcoh.headers.get("x-results-state"),
    )


def test_the_hydrogen_cards_read_the_served_runs_lcoh_not_the_live_config(
    client, site, monkeypatch
):
    monkeypatch.setattr(
        results_router, "_workbook_template", lambda: {"id": "eh_datacenter"}
    )
    project = site(_hydrogen_site(), name="gr18_h2")
    assert client.post("/api/simulation/run").status_code == 200
    st = _wait_idle(client)
    assert st["status"] == "completed", str(st)[:600]
    cards, total, _, _ = _read(client)
    solved_kg = total["lcoh_eur_per_kg_h2"]
    assert solved_kg and cards["hydrogen_cost"]["value"] == pytest.approx(solved_kg)

    # After the solve: the live config's discount rate and the electrolyser's cost both move.
    solved_rate = client.get("/api/simulation/solver_config").json()["discount_rate"]
    moved_rate = solved_rate + 0.05
    r = client.put("/api/simulation/solver_config", json={"discount_rate": moved_rate})
    assert r.status_code == 200, r.text
    assert client.get("/api/simulation/solver_config").json()[
        "discount_rate"
    ] == pytest.approx(moved_rate)
    row = next(
        r
        for r in client.get("/api/network/links").json()
        if r["name"] == "electrolyser"
    )
    r = client.put(
        "/api/network/links/electrolyser", json={**row, "overnight_cost": 900_000.0}
    )
    assert r.status_code == 200, r.text
    assert _kinds(_flow(client, project))["optimisation"] == "stale"

    seen = []

    def spy(n, cfg, **kw):
        seen.append(
            (cfg.discount_rate, kw["result_df"].__self__.source, kw["price_limit"])
        )
        return compute_lcoh(n, cfg, **kw)

    monkeypatch.setattr(results_router, "compute_lcoh", spy)
    cards, total, h_state, l_state = _read(client)
    assert (h_state, l_state) == (OUT_OF_DATE, OUT_OF_DATE)
    # The cards equal `get_lcoh` for the served run, and that run's figure is the solve's own.
    assert cards["hydrogen_cost"]["value"] == pytest.approx(total["lcoh_eur_per_kg_h2"])
    assert cards["hydrogen_cost"]["value"] == pytest.approx(solved_kg)
    # Both reads passed the served run's own config, frames and price limit, never the live rate.
    assert len(seen) == 2 and seen[0] == seen[1], seen
    assert seen[0] == (pytest.approx(solved_rate), "snapshot", None)
    hours = 3.0
    assert cards["hydrogen_output"]["value"] == pytest.approx(
        total["h2_produced_mwh"] / MWH_PER_KG_H2 / hours
    )
