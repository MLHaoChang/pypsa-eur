"""The note beside a battery's size and the NPV: the sizing's cell life against the finance step's (issue 05)."""

from __future__ import annotations

import dataclasses
import time

from services.results.finance_case import short_lived_cells
from services.solver import battery_wear


def _wait(client, url):
    for _ in range(600):
        r = client.get(url).json()
        if r.get("status") not in ("running", "queued"):
            return r
        time.sleep(0.2)
    raise TimeoutError(url)


def test_the_battery_the_sizing_gave_longer_lived_cells_is_named_with_both_lives(
    client, session_ctx, monkeypatch
):
    from services.finance import engine

    cases, run_case = [], engine.run_case
    monkeypatch.setattr(
        engine,
        "run_case",
        lambda case, *a, **k: cases.append(case) or run_case(case, *a, **k),
    )
    r = client.post("/api/projects/from_template/eh_h2_hub", params={"name": "cells"})
    assert r.status_code in (200, 201), r.text
    # A result from before the sizing charged the wear of the cells.
    with monkeypatch.context() as before:
        before.setattr(battery_wear, "batteries", lambda n, cfg: {})
        assert client.post("/api/simulation/run").status_code == 200
        assert _wait(client, "/api/simulation/status")["status"] == "completed"
    assert client.post("/api/results/investment_case", json={}).status_code == 200
    study = _wait(client, "/api/results/investment_case")
    ctx = session_ctx(client)
    n, cfg = ctx.network, ctx.solver_state["solver_config"]

    # The finance step's own record is the reference: same battery, same lives.
    record = {d.asset: d for d in cases[-1].degradation}
    d = record["bess_new"]
    assert d.scheduled and d.binding == "degradation" and d.stated_life_years == 25.0
    named = [
        {
            "asset": "bess_new",
            "part": "energy",
            "sizing_years": 25.0,
            "finance_years": d.life_years,
            "sizing_can_count": True,
        }
    ]
    assert study["report"]["stale"] is False
    # `site_battery` stands already: the sizing chose nothing there.
    assert study["short_lived_cells"] == named == short_lived_cells(n, cfg)

    def cells(cfg_default=cfg.default_lifetime, **finance):
        changed = {"finance": {**cfg.finance, **finance}}
        return short_lived_cells(
            n, dataclasses.replace(cfg, default_lifetime=cfg_default, **changed)
        )

    assert cells(replacement_rule="fixed") == []  # finance shortens nothing
    # A blank or endless life is annuitised over the config's default.
    life = n.storage_units.at["bess_new", "inv_energy_lifetime"]
    for blank in (float("nan"), float("inf")):
        n.storage_units.loc["bess_new", "inv_energy_lifetime"] = blank
        assert [c["sizing_years"] for c in cells()] == [cfg.default_lifetime]
        assert [c["sizing_years"] for c in cells(cfg_default=30.0)] == [30.0]
    n.storage_units.loc["bess_new", "inv_energy_lifetime"] = life
    weights = n.snapshot_weightings["objective"].copy()
    n.snapshot_weightings["objective"] = weights * 0.5
    assert cells() == named  # half a year solved: its cycles are scaled to a full one
    n.snapshot_weightings["objective"] = weights
    n.storage_units.loc["bess_new", "inv_energy_lifetime"] = d.life_years
    assert cells() == []  # the sizing was told the same life
    n.storage_units.loc["bess_new", "inv_energy_lifetime"] = life
    n.storage_units.loc["bess_new", "p_nom_extendable"] = False
    assert cells() == []
    n.storage_units.loc["bess_new", "p_nom_extendable"] = True
    n.storage_units.loc["bess_new", "carrier"] = "H2"
    assert cells() == []  # a tank has no cells
    n.storage_units.loc["bess_new", "carrier"] = "battery"
    n.storage_units.loc["bess_new", "p_nom_opt"] = 0.0
    assert cells() == []  # nothing was built

    # An edit makes the case out of date: no note until it is run again.
    n.storage_units.loc["bess_new", "p_nom_opt"] = 1.0
    out = client.get("/api/results/investment_case").json()
    assert out["report"]["stale"] is True and "short_lived_cells" not in out


def test_a_battery_sized_with_its_wear_is_not_named(client, session_ctx):
    r = client.post("/api/projects/from_template/eh_microgrid", params={"name": "worn"})
    assert r.status_code in (200, 201), r.text
    # Without the island limits the battery cycles deeply, where the sizing's life (every cycle counted as a full
    # one) is close to the finance step's. A battery that keeps a reserve cycles less deeply, and lasts longer there.
    session_ctx(client).solver_state["solver_config"].island_constraints = False
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait(client, "/api/simulation/status")["status"] == "completed"
    ctx = session_ctx(client)
    n, cfg = ctx.network, ctx.solver_state["solver_config"]
    (wear,) = (w for w in battery_wear.charged(n) if w["asset"] == "bess_new")
    assert wear["mwh"] > 1 and wear["life_years"] < 20  # built, and worn before 25
    assert short_lived_cells(n, cfg) == []
    del n.meta[battery_wear.META_KEY]  # the same result, had the sizing not charged it
    (named,) = short_lived_cells(n, cfg)
    # Named from one year apart: up to that it is the finance step's whole years.
    for apart, count in ((0.9, 0), (1.5, 1)):
        n.meta[battery_wear.META_KEY] = {
            "charged": [{**wear, "life_years": named["finance_years"] + apart}]
        }
        assert len(short_lived_cells(n, cfg)) == count
    del n.meta[battery_wear.META_KEY]
    assert named["sizing_years"] == 25.0
    assert abs(named["finance_years"] - wear["life_years"]) < 2
    assert named["sizing_can_count"] is True
    # Cells with a life but no cost of their own: solving again cannot count their wear.
    n.storage_units.loc["bess_new", "inv_energy_overnight"] = float("nan")
    assert battery_wear.not_charged(n, cfg) == ["bess_new"]
    for c in short_lived_cells(n, cfg):
        assert c["sizing_can_count"] is False
