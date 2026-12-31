"""One chain per use case, from the template to the last step: what one step solved is what the
next step uses (engine check E7).

Every expected value is worked out here from the network file the solve saved, never taken from
another answer of the app. Faults the check found and that are still open are not asserted here.

About four minutes in all, so `slow`: out of the quick local loops (`-m 'not slow'`). CI splits the
suite by file and runs each file in one shard, so these run once per full run.
"""

from __future__ import annotations

import io
import json
import time
from collections import Counter

import openpyxl
import pypsa
import pytest
import yaml
from gridspine.drivers import campus_study
from scipy.optimize import brentq

pytestmark = [pytest.mark.live_solve, pytest.mark.slow]

HOURS = 8760.0


# ── drive the app ────────────────────────────────────────────────────────────


def _ok(r):
    assert r.status_code < 300, (r.request.url.path, r.status_code, r.text[:600])
    return r.json()


def _until(read, done, timeout: float = 600.0):
    end = time.time() + timeout
    while time.time() < end:
        got = read()
        if done(got):
            return got
        time.sleep(0.3)
    raise AssertionError(f"timed out on {got}")


def _job(client, job: dict) -> None:
    got = _until(
        lambda: next(
            j
            for j in _ok(client.get("/api/simulation/queue"))["jobs"]
            if j["id"] == job["id"]
        ),
        lambda j: j["status"] in ("completed", "failed", "aborted", "interrupted"),
    )
    assert got["status"] == "completed", got


def _new(client, template: str, name: str) -> None:
    _ok(client.post(f"/api/projects/from_template/{template}", params={"name": name}))
    site = {"lat": 52.0, "lng": 8.0, "confirmed": True, "source": "manual"}
    _ok(
        client.put(
            f"/api/projects/{name}/site-anchor",
            json={
                "anchor": site,
                # A template project starts with its example site's location.
                "expected_revision": _ok(
                    client.get(f"/api/projects/{name}/site-anchor")
                )["revision"],
            },
        )
    )


def _save(client, name: str) -> None:
    _ok(client.post(f"/api/projects/{name}", params={"force": True, "rebind": True}))


def _solve(client, name: str) -> None:
    """Save, solve as the header does, save the result."""
    _save(client, name)
    _job(client, _ok(client.post("/api/simulation/queue", json={"project_id": name})))
    _save(client, name)


def _study(client, key: str, body: dict | None = None) -> dict:
    _ok(client.post(f"/api/results/{key}", json=body or {}))
    got = _until(
        lambda: client.get(f"/api/results/{key}").json(),
        lambda b: b.get("status") != "running",
    )
    assert got["status"] == "done", got
    return got


def _grid_run(client, name: str, *, invest: bool = False) -> dict:
    base = f"/api/campus-electrical/{name}"
    _ok(client.post(f"{base}/draft", json={"overwrite": True}))
    _job(client, _ok(client.post(f"{base}/run", json={"k": 1, "invest": invest})))
    return _ok(client.get(base))


def _edit(client, table: str, name: str, **fields) -> None:
    row = next(x for x in _ok(client.get(f"/api/network/{table}")) if x["name"] == name)
    _ok(client.put(f"/api/network/{table}/{name}", json={**row, **fields}))


def _case_lines(client) -> list[dict]:
    r = client.get("/api/results/investment_case/export.xlsx")
    assert r.status_code == 200, r.text[:300]
    sheet = openpyxl.load_workbook(io.BytesIO(r.content), data_only=True)[
        "CashflowLines"
    ]
    head, *rows = sheet.iter_rows(values_only=True)
    return [dict(zip(head, row)) for row in rows]


# ── work the expected values out from the saved network ──────────────────────


def _built(n: pypsa.Network) -> dict[str, float]:
    """Every unit the solve built or kept, MW. The grid itself stands on the connection's far side."""
    size = {**n.generators.p_nom_opt, **n.storage_units.p_nom_opt}
    return {k: float(v) for k, v in size.items() if v > 1e-3}


def _campus_units(doc: dict) -> dict[str, float]:
    val = lambda x: x["value"] if isinstance(x, dict) else x  # noqa: E731
    units = yaml.safe_load(doc["campus_yaml"])["campus"]["units"]
    return {
        u["pypsa_name"]: float(val(u["p_mw"]))
        for u in units.values()
        if val(u["kind"]) != "load"
    }


def _overnight(n: pypsa.Network) -> float:
    """What the solve's new units cost to buy, EUR."""
    g = n.generators[n.generators.p_nom_extendable]
    s = n.storage_units[n.storage_units.p_nom_extendable]
    per_mw = s.inv_power_overnight + s.max_hours * s.inv_energy_overnight
    return float((g.p_nom_opt * g.overnight_cost).sum() + (s.p_nom_opt * per_mw).sum())


def _inflation(folder) -> float:
    """The inflation the project is saved with; its costs are in constant money, so the rate must be real."""
    settings = json.loads((folder / "solver_config.json").read_text())
    assert settings["annuity_rate_basis"] == "real" and settings["inflation_rate"] > 0
    return settings["inflation_rate"]


def _yearly(n: pypsa.Network, inflation: float) -> float:
    """The new units' yearly cost, EUR: each part's annuity over its own life at the real rate, plus fixed O&M."""

    def annuity(years, nominal):
        rate = (1 + nominal) / (1 + inflation) - 1
        return rate / (1 - (1 + rate) ** -years)

    g = n.generators[n.generators.p_nom_extendable]
    s = n.storage_units[n.storage_units.p_nom_extendable]
    per_mw = (
        s.inv_power_overnight * annuity(s.inv_power_lifetime, s.discount_rate)
        + s.max_hours
        * s.inv_energy_overnight
        * annuity(s.inv_energy_lifetime, s.discount_rate)
        + s.fom_cost
    )
    return float(
        (
            g.p_nom_opt
            * (g.overnight_cost * annuity(g.lifetime, g.discount_rate) + g.fom_cost)
        ).sum()
        + (s.p_nom_opt * per_mw).sum()
    )


def _spent(client, lines, of=lambda line: True) -> float:
    """The investment lines in the money of the first year of operation, in which the costs are
    stated: each payment is in the money of its own year (E5-24)."""
    growth = _ok(client.get("/api/simulation/finance"))["finance"]["escalation"][
        "capex"
    ]
    first = min(x["year"] for x in lines if x["value_stream"] != "capex")
    return -sum(
        x["amount"] * (1 + growth) ** (first - x["year"])
        for x in lines
        if x["value_stream"] == "capex" and of(x)
    )


def _irr(lines: list[dict]) -> float:
    cash = Counter()
    for line in lines:
        if line["value_stream"] != "corporate_tax":
            cash[line["year"]] += line["amount"]
    first = min(cash)
    npv = lambda i: sum(  # noqa: E731
        v / (1 + i) ** (y - first) for y, v in cash.items()
    )
    return brentq(npv, -0.5, 1.0)


# ── the three use cases ──────────────────────────────────────────────────────


def test_power_producer_the_solve_pays_into_the_investment_case(
    client, project_storage_dir, monkeypatch
):
    # The outage screen of all 8,760 hours takes up to an hour and has its own tests
    # (tests/gridspine/test_planning_every_hour.py). Nothing here reads it, so it screens one day.
    every_hour = campus_study._every_hour

    def first_day(*args):
        hours, lacking = every_hour(*args)
        return hours[:24], lacking

    monkeypatch.setattr(campus_study, "_every_hour", first_day)
    name = "Chain power producer"
    _new(client, "eh_ipp_hybrid", name)
    _solve(client, name)
    n = pypsa.Network(project_storage_dir(name) / "network.nc")

    doc = _grid_run(client, name)
    built = _built(n)
    built.pop("grid")
    assert _campus_units(doc) == pytest.approx(built, rel=1e-6)

    _study(client, "investment_case")
    lines = _case_lines(client)
    stream = Counter()
    for line in lines:
        stream[line["value_stream"], line["year"]] += line["amount"]
    fin = _ok(client.get("/api/simulation/finance"))["finance"]
    spent = _spent(
        client, lines, lambda line: line["asset"] in (None, "not_established")
    )
    # The library's 2025 prices, in the case's 2030 money (MONEY-YEAR-2).
    in_2030 = (1 + fin["escalation"]["capex"]) ** 5
    assert spent == pytest.approx(
        _overnight(n) * in_2030 * (1 + fin["contingency_share"]), rel=1e-6
    )

    # The objective is yearly equipment cost + variable cost - what the grid paid net.
    w = n.snapshot_weightings.objective
    yearly = _yearly(n, _inflation(project_storage_dir(name)))
    discharge = n.storage_units_t.p.clip(lower=0).mul(w, axis=0).sum()
    variable = float((discharge * n.storage_units.marginal_cost).sum())
    first = min(y for s, y in stream if s == "energy_export")
    net_from_grid = sum(
        stream[s, first] for s in ("energy_export", "energy_wholesale", "energy_import")
    )
    assert net_from_grid == pytest.approx(
        yearly + variable - n.objective - n.objective_constant, rel=1e-5
    )

    report = _ok(client.get("/api/results/investment_case/report"))
    irr = _irr(lines)
    assert report["project_irr_pre_tax"] == pytest.approx(irr, abs=1e-8)

    # One input changed: the case and the grid run both say so.
    _edit(client, "links", "grid_export", p_nom=60.0)
    _save(client, name)
    assert _ok(client.get("/api/results/investment_case"))["report"]["stale"] is True
    assert _ok(client.get(f"/api/campus-electrical/{name}"))["stale"] is True


def test_data_centre_the_grid_equipment_reaches_the_investment_case(
    client, project_storage_dir
):
    name = "Chain data centre"
    _new(client, "eh_datacenter", name)
    _solve(client, name)
    n = pypsa.Network(project_storage_dir(name) / "network.nc")
    built = _built(n)
    built.pop("grid_supply")

    _study(client, "eh_study", {"budget_solves": 4})
    hub = _ok(client.get("/api/results/eh_reference_design"))["sections"]
    sizing = hub["sizing"]["payload"]
    on_site = n.generators.index.intersection(list(built))
    assert sizing["total_p_nom_mw"] == pytest.approx(
        n.generators.p_nom_opt[on_site].sum(), rel=1e-6
    )
    assert sizing["grid_connection_mw"] == pytest.approx(
        n.links.p_nom_opt["grid_import"], rel=1e-6
    )
    assert hub["cost"]["payload"]["total_system_cost_eur"] == pytest.approx(
        n.objective, rel=1e-6
    )

    def spent() -> float:
        _study(client, "investment_case")
        return _spent(client, _case_lines(client))

    without = spent()
    fin = _ok(client.get("/api/simulation/finance"))["finance"]
    assert without == pytest.approx(
        _overnight(n) * (1 + fin["contingency_share"]), rel=1e-6
    )

    doc = _grid_run(client, name, invest=True)
    assert _campus_units(doc) == pytest.approx(built, rel=1e-6)
    bought = sum(x["capex_eur"] for x in doc["results"]["investment"])
    assert bought > 0
    assert _ok(client.get("/api/results/investment_case"))["report"]["stale"] is True
    assert spent() - without == pytest.approx(
        bought * (1 + fin["contingency_share"]), rel=1e-6
    )


def test_microgrid_a_changed_project_ends_where_a_new_one_does(
    client, project_storage_dir
):
    """One input changed after the plan and the hub study, then each step again: the figures of
    a project that had the input from the start. The grid run follows once, to stay short."""

    def steps(name: str) -> dict:
        _solve(client, name)
        n = pypsa.Network(project_storage_dir(name) / "network.nc")
        _study(client, "eh_study", {"budget_solves": 4})
        hub = _ok(client.get("/api/results/eh_reference_design"))["sections"]
        cost = hub["cost"]["payload"]["total_system_cost_eur"]
        assert cost == pytest.approx(n.objective, rel=1e-6)
        # The hospital's only feeder is out for its failures times its repair hours, in the bad case the
        # run judges, whatever the units do: the certified outage hours cannot be below that.
        outage = hub["certification"]["payload"]["lole_h_per_year"]
        feeder = n.links.loc["hospital_feeder"]
        out = feeder.failures_per_year_bad * feeder.repair_hours_bad
        assert outage >= out * (1 - 1e-9) > 0
        return {"cost": cost, "outage": outage, "built": _built(n)}

    changed, fresh = "Chain microgrid", "Chain microgrid from new"
    _new(client, "eh_microgrid", changed)
    _solve(client, changed)
    before = pypsa.Network(project_storage_dir(changed) / "network.nc").objective
    _study(client, "eh_study", {"budget_solves": 4})
    _edit(client, "generators", "pv_plant", p_nom=6.0)
    hub = _ok(client.get("/api/results/eh_study"))
    assert hub["edited_since_study"] is True
    after = steps(changed)
    assert after["cost"] > before * 1.1

    _new(client, "eh_microgrid", fresh)
    _edit(client, "generators", "pv_plant", p_nom=6.0)
    new = steps(fresh)
    assert after["cost"] == pytest.approx(new["cost"], rel=1e-6)
    assert after["outage"] == pytest.approx(new["outage"], rel=1e-6)
    assert after["built"] == pytest.approx(new["built"], rel=1e-4, abs=1e-3)

    doc = _grid_run(client, fresh)
    new["built"].pop("mainland_supply")
    assert _campus_units(doc) == pytest.approx(new["built"], rel=1e-6)
    assert doc["stale"] is False and doc["results"]["compliance"]
