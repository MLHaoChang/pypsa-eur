"""The CO2 price reaches an emitter whose marginal_cost is a time series.

PyPSA reads `generators_t.marginal_cost` wherever a generator has a column
there and ignores the scalar. `_apply_modelling_assumptions` step 2 used to:

  * (uniform `co2_price`) bump only the SCALAR, so an emitter with a cost
    series silently lost its CO2 cost;
  * (`co2_price_per_period`) write scalar base + surcharge into the series
    table, overwriting the user's own series.

Both now add the surcharge onto the dense cost — the series where there is
one, the scalar elsewhere — and `restore` puts every value back exactly
(gatekeeper finding on ticket 03, 2026-10-20).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.solver.assumptions import _apply_modelling_assumptions
from services.solver_service import SolverConfig

# 0.2 tCO2/MWh_th at efficiency 0.5 and 50 EUR/tCO2 → 20 EUR/MWh_el.
SURCHARGE = 0.2 * 50.0 / 0.5


def _dense(n) -> pd.DataFrame:
    return n.get_switchable_as_dense("Generator", "marginal_cost")


def _add(n):
    n.add("Bus", "B")
    n.add("Load", "L", bus="B", p_set=50.0)
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Generator", "G_series", bus="B", carrier="gas", p_nom=100.0,
          marginal_cost=10.0, efficiency=0.5)
    n.add("Generator", "G_scalar", bus="B", carrier="gas", p_nom=100.0,
          marginal_cost=10.0, efficiency=0.5)


def _single():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    _add(n)
    n.generators_t.marginal_cost["G_series"] = [1.0, 2.0, 3.0]
    return n


def _multi():
    n = pypsa.Network()
    idx = pd.MultiIndex.from_product(
        [[2030, 2040], pd.date_range("2030-01-01", periods=2, freq="h")],
        names=["period", "timestep"])
    n.set_snapshots(idx)
    n.investment_periods = [2030, 2040]
    _add(n)
    n.generators_t.marginal_cost["G_series"] = [1.0, 2.0, 3.0, 4.0]
    return n


def _cfg(**kw) -> SolverConfig:
    return SolverConfig(**kw)


def test_a_uniform_co2_price_reaches_a_cost_series():
    n = _single()
    restore, _ = _apply_modelling_assumptions(n, _cfg(co2_price=50.0), lambda m: None)
    dense = _dense(n)
    assert np.allclose(dense["G_series"], [1 + SURCHARGE, 2 + SURCHARGE, 3 + SURCHARGE])
    assert np.allclose(dense["G_scalar"], 10 + SURCHARGE)
    restore()
    assert list(n.generators_t.marginal_cost["G_series"]) == [1.0, 2.0, 3.0]
    assert "G_scalar" not in n.generators_t.marginal_cost.columns
    assert float(n.generators.at["G_series", "marginal_cost"]) == 10.0
    assert float(n.generators.at["G_scalar", "marginal_cost"]) == 10.0


def test_a_per_period_co2_price_adds_onto_the_users_series():
    n = _multi()
    cfg = _cfg(co2_price=50.0, co2_price_per_period={2030: 50.0, 2040: 100.0})
    restore, _ = _apply_modelling_assumptions(n, cfg, lambda m: None)
    dense = _dense(n)
    assert np.allclose(dense["G_series"],
                       [1 + SURCHARGE, 2 + SURCHARGE, 3 + 2 * SURCHARGE, 4 + 2 * SURCHARGE])
    assert np.allclose(dense["G_scalar"],
                       [10 + SURCHARGE] * 2 + [10 + 2 * SURCHARGE] * 2)
    restore()
    assert list(n.generators_t.marginal_cost["G_series"]) == [1.0, 2.0, 3.0, 4.0]
    assert "G_scalar" not in n.generators_t.marginal_cost.columns


# ── E1-06: an hourly efficiency ──────────────────────────────────────────────

def test_the_solve_pays_co2_at_the_hourly_efficiency():
    """10 MW for a year at 50 %, 0.2 t/MWh of fuel, 100 EUR/t: 87 600 MWh x 0.4 t x 100 EUR."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.snapshot_weightings.loc[:, :] = 8760 / 4
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Bus", "B")
    n.add("Load", "L", bus="B", p_set=10.0)
    n.add("Generator", "G", bus="B", carrier="gas", p_nom=10.0, marginal_cost=50.0)
    n.generators_t.efficiency["G"] = 0.5
    restore, _ = _apply_modelling_assumptions(n, _cfg(co2_price=100.0), lambda m: None)
    n.optimize(solver_name="highs")
    restore()
    assert n.objective - 87_600 * 50.0 == pytest.approx(3_504_000.0)
    from services.compare.emissions import _compute_emissions_summary
    kt = _compute_emissions_summary(n, [], False, True).total_kt.total
    assert kt * 1000 * 100.0 == pytest.approx(3_504_000.0)
    # The Emissions page: the unit's intensity is what its hours gave, not the single value's 0.2.
    from services.results.emissions import compute_emissions
    from tests.test_homer_fuel_curve import _result_df
    (row,) = compute_emissions(n, "lopf", result_df=_result_df)["by_generator"]
    assert row["tCO2"] == pytest.approx(35_040.0)
    assert row["intensity_tCO2_per_MWh_out"] == pytest.approx(0.4)


@pytest.mark.parametrize("single", [0.5, 1.0, 0.0])
@pytest.mark.parametrize("cost_series", [True, False])
def test_each_hour_is_priced_at_its_own_efficiency(cost_series, single):
    """The single value fills only an hour the series leaves empty; an hour at 0 reads 1, as in Emissions."""
    n = _single()
    name = "G_series" if cost_series else "G_scalar"
    n.generators.at[name, "efficiency"] = single
    n.generators_t.efficiency[name] = [0.4, np.nan, 0.0]
    base = np.array([1.0, 2.0, 3.0]) if cost_series else np.full(3, 10.0)
    said = []
    restore, _ = _apply_modelling_assumptions(n, _cfg(co2_price=50.0), said.append)
    assert np.allclose(_dense(n)[name], base + 10.0 / np.array([0.4, single or 1.0, 1.0]))
    other = "G_scalar" if cost_series else "G_series"
    assert np.allclose(_dense(n)[other], (10.0 if cost_series else np.array([1.0, 2.0, 3.0])) + SURCHARGE)
    surcharge = SURCHARGE + 10.0 * np.mean([1 / 0.4, 1 / (single or 1.0), 1.0])
    assert any(f"(sum surcharge {surcharge:.2f} EUR/MWh)" in m for m in said)
    restore()
    assert ("G_scalar" in n.generators_t.marginal_cost.columns) is False
    assert list(n.generators_t.marginal_cost["G_series"]) == [1.0, 2.0, 3.0]
    assert list(n.generators.marginal_cost) == [10.0, 10.0]


def test_a_per_period_price_reads_the_hourly_efficiency():
    n = _multi()
    n.generators_t.efficiency["G_scalar"] = [0.4, 0.5, 0.4, 0.5]
    cfg = _cfg(co2_price=50.0, co2_price_per_period={2030: 50.0, 2040: 100.0})
    restore, _ = _apply_modelling_assumptions(n, cfg, lambda m: None)
    assert np.allclose(_dense(n)["G_scalar"], [10 + 25.0, 10 + 20.0, 10 + 50.0, 10 + 40.0])
    restore()
    assert "G_scalar" not in n.generators_t.marginal_cost.columns


def test_a_carrier_without_co2_is_not_priced_whatever_its_hourly_efficiency():
    n = _single()
    n.add("Generator", "wind", bus="B", carrier="wind", p_nom=1.0, efficiency=1.0)
    n.generators_t.efficiency["wind"] = 0.5
    restore, _ = _apply_modelling_assumptions(n, _cfg(co2_price=50.0), lambda m: None)
    assert np.allclose(_dense(n)["wind"], 0.0)
    restore()


def test_a_solve_from_before_reads_out_of_date_only_where_the_price_changed():
    """The input fingerprint carries the rule's mark for a priced emitter with an hourly efficiency."""
    from types import SimpleNamespace

    from services import workflow_tools as W
    from services.co2_override import priced_by_hourly_efficiency

    def marked(n, cfg):
        ctx = SimpleNamespace(network=n, solver_state={"solver_config": cfg}, storage_dir=None, user_ts={},
                              network_revision=0)
        now = W._network_input_fingerprint(ctx)
        with pytest.MonkeyPatch.context() as m:
            m.setattr("services.co2_override.priced_by_hourly_efficiency", lambda *a: [])
            return W._network_input_fingerprint(ctx) != now

    n = _single()
    priced = _cfg(co2_price=50.0)
    assert not marked(n, priced)
    n.generators_t.efficiency["G_scalar"] = [0.4, 0.5, 0.6]
    assert marked(n, priced) and not marked(n, _cfg())
    # A price per period counts on a multi-period network only, as in the solve.
    per_period = _cfg(co2_price_per_period={"2030": 5.0})
    assert priced_by_hourly_efficiency(n, per_period) == []
    multi = _multi()
    multi.generators_t.efficiency["G_scalar"] = 0.4
    assert priced_by_hourly_efficiency(multi, per_period) == ["G_scalar"]
    n.carriers.loc["gas", "co2_emissions"] = 0.0
    assert not marked(n, priced)
