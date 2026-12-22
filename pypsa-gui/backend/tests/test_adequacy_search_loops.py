# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The reliability loops through their routes, on networks small enough that
the right answer is known (E8-06 to E8-09). Real solves, real sampling."""

import time

import numpy as np
import pandas as pd
import pypsa
import pytest

COUPLING = "/api/results/coupling_loop"
DRAWS = {"draws": 2000, "seed": 5}


def _network(*, firm=(60.0,), candidates=4, scale=1.0, capital_cost=7.3e6) -> pypsa.Network:
    """One day of 100 MW with one hour of 130 MW, and 15 MW candidates."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC", country="AA")
    load = np.full(24, 100.0)
    load[18] = 130.0
    n.add("Load", "l", bus="b", p_set=pd.Series(load * scale, n.snapshots))
    outages = dict(outage_rate_basis="EFORd", mttr_hours=4.0)
    for i, size in enumerate(firm):
        n.add("Generator", f"firm{i}", bus="b", carrier="gas", p_nom=size * scale, marginal_cost=10.0,
              outage_rate_value=0.001, **outages)
    for i in range(candidates):
        n.add("Generator", f"pk{i}", bus="b", carrier="gas", p_nom_extendable=True, p_nom_max=15.0 * scale,
              capital_cost=capital_cost * (1 + i * 0.005), marginal_cost=250.0, outage_rate_value=0.05, **outages)
    return n


@pytest.fixture
def loop(client, install_network):
    def run(network, url, *, config=None, **body) -> dict:
        install_network(network)
        r = client.put("/api/simulation/solver_config",
                       json={"solver_name": "highs", "voll": 3000.0, **(config or {})})
        assert r.status_code == 200, r.text
        r = client.post(url, json={**DRAWS, **body})
        assert r.status_code == 200, r.text
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            out = client.get(url).json()
            if out["status"] != "running":
                return out
            time.sleep(0.05)
        raise AssertionError("the loop did not finish")
    return run


def _caps(out) -> list:
    return [(round(r["eps_permyriad"], 6), r["condition"], (r["mc"] or {}).get("lole_hours"))
            for r in out["iterations"]]


@pytest.fixture(scope="module")
def reference():
    return {}


def test_the_coupling_loop_searches_between_a_miss_and_an_infeasible_cap(loop):
    """E8-06: 100 gives 4.04 h, 25 has no plan, 50 gives 1.33 h; target 2 h."""
    out = loop(_network(), COUPLING, target_lole_h=2.0)
    assert out["status"] == "met", out["verdict"]
    assert 50.0 <= out["eps_star"] < 100.0
    assert out["final"]["mc"]["lole_hours"] <= 2.0


def test_the_coupling_loop_gives_one_answer_at_every_size(loop):
    """E8-07 (A10): 100 kW, 100 MW and 10 GW, the same rows and the same end."""
    small, medium, large = (loop(_network(scale=s), COUPLING, target_lole_h=2.0) for s in (1e-3, 1.0, 100.0))
    assert medium["status"] == "met"
    for other in (small, large):
        assert (other["status"], other["eps_star"]) == ("met", pytest.approx(medium["eps_star"]))
        assert _caps(other) == _caps(medium)


CHEAP = dict(capital_cost=1000.0)            # building is always cheaper than shedding


def test_no_cap_is_proposed_when_the_plan_without_one_meets_the_target(loop, client):
    out = loop(_network(**CHEAP), COUPLING, target_lole_h=10.0, restore="final")
    assert out["status"] == "met"
    assert out["eps_star"] is None and out["final"]["mc"]["lole_hours"] <= 10.0
    assert "no energy cap is needed" in out["verdict"].lower()
    assert "10,000" not in out["verdict"] and "10000" not in out["verdict"]
    assert client.get("/api/simulation/solver_config").json()["ens_cap_permyriad"] is None
    assert out["base_restored"] is True


def test_the_users_own_cap_is_never_loosened(loop, client):
    """A1: 80 is the user's own cap and it passes, so nothing looser is tried."""
    out = loop(_network(**CHEAP), COUPLING, target_lole_h=10.0, config={"ens_cap_permyriad": 80.0})
    assert (out["status"], out["eps_star"], out["solves_used"]) == ("met", 80.0, 1)
    assert "already met" in out["verdict"] and "looser" in out["verdict"]


def test_a_typed_start_looser_than_the_users_own_cap_starts_at_that_cap(loop):
    out = loop(_network(**CHEAP), COUPLING, target_lole_h=10.0, eps0=500.0,
               config={"ens_cap_permyriad": 80.0})
    assert _caps(out)[0][0] == 80.0 and out["eps_star"] == 80.0


def test_a_network_with_no_feasible_plan_at_all_says_so(loop, monkeypatch):
    """A5: infeasible at the loosest cap too, so the standard is not the cause."""
    from services.adequacy import sweep

    asked = []

    def infeasible(cfg, n, lock, log_queue, sink):
        asked.append(cfg.ens_cap_permyriad)
        sink.update(_status="warning", _condition="infeasible")

    monkeypatch.setattr(sweep, "_solve_once", infeasible)
    out = loop(_network(), COUPLING, target_lole_h=2.0)
    assert (out["status"], out["proof"], asked) == ("unreachable", "none_feasible", [100.0, 10_000.0])
    assert "even without an energy cap" in out["verdict"] and "10" not in out["verdict"]


@pytest.mark.parametrize("own, multiple, loosest", [
    (None, None, 10_000.0), (0.0, None, 10_000.0), (None, 2.0, 10_000.0),
    (None, 0.5, 20_000.0), (80.0, 0.5, 80.0),
])
def test_the_loosest_cap_is_the_users_own_or_no_cap_at_all(own, multiple, loosest):
    from services.adequacy.coupling_loop_runner import loosest_cap

    assert loosest_cap(own, multiple) == loosest
