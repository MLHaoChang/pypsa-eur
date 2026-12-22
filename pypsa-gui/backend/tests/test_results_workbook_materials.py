"""The results workbook never adds tonnes to MWh (microgrid walkthrough issue 13)."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from tests.test_results_workbook_views import HORIZON, _build, _key, _wb

HOURS, WEIGHT = 4, 2190.0


@pytest.fixture(scope="module", params=[1.0, 0.002])  # 50 MW and 100 kW of power load
def solved(request):
    """A power load beside an ore load; the ore bus counts tonnes. A crusher
    takes 0.02 MWh per tonne."""
    scale = request.param
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.snapshot_weightings.loc[:, :] = WEIGHT
    n.add("Carrier", ["AC", "gas", "ore"])
    n.add("Bus", "A", carrier="AC")
    n.add("Bus", "ore_bus", carrier="ore", unit="t")
    n.add("Load", "L", bus="A", p_set=50.0 * scale)
    n.add("Load", "mill", bus="ore_bus", p_set=300.0 * scale)
    n.add("Generator", "gas", bus="A", carrier="gas", p_nom=100.0, marginal_cost=45.0)
    n.add(
        "Generator",
        "mine",
        bus="ore_bus",
        carrier="ore",
        p_nom=900.0,
        marginal_cost=2.0,
    )
    n.optimize(solver_name="highs")
    n.model.solver_model = None  # so a test can copy the network
    return n, scale


def _tables(ws) -> list[str]:
    return [str(r[0].value) for r in ws.iter_rows() if isinstance(r[0].value, str)]


def test_energy_served_leaves_the_tonnes_out(solved):
    from services.results_workbook.overview import overview_figures
    from tests.test_results_workbook_views import SolverConfig, _rdf

    n, scale = solved
    served = overview_figures(n, SolverConfig(), None, _rdf).line("energy_served")
    assert served.total == pytest.approx(50.0 * scale * HOURS * WEIGHT / 1e3)


def test_lost_tonnes_are_not_taken_from_the_energy(solved):
    from services.results_workbook.overview import _energy_served
    from tests.test_results_workbook_views import _rdf

    n, scale = solved
    lost = pd.DataFrame({"mill": 10.0 * scale, "L": 1.0 * scale}, index=n.snapshots)
    served, _ = _energy_served(n, {"lost_load_t": lost}, _rdf)
    assert served == pytest.approx(49.0 * scale * HOURS * WEIGHT)


def test_the_dispatch_and_price_sheets_name_the_tonnes(solved):
    n, scale = solved
    wb = _wb(_build(n, ["dispatch", "prices"]))
    ws = wb["Dispatch"]
    assert _key(ws, "Generation — gas", HORIZON) == pytest.approx(
        50.0 * scale * HOURS * WEIGHT
    )
    assert _key(ws, "Generation, materials — ore", HORIZON) == pytest.approx(
        300.0 * scale * HOURS * WEIGHT
    )
    assert _key(ws, "Generation, materials — ore", HORIZON, col=2) == "t"
    text = "\n".join(_tables(ws))
    assert "Materials by carrier and period" in text
    assert "Generator dispatch, materials" in text and "Load, materials" in text
    prices = wb["Prices"]
    assert _key(prices, "Mean price — ore_bus", HORIZON, col=2) == "EUR/t"
    assert _key(prices, "Mean price — A", HORIZON, col=2) == "EUR/MWh"


@pytest.mark.parametrize("static_only", [False, True])
def test_the_comparisons_total_load_leaves_the_tonnes_out(
    solved, static_only, monkeypatch
):
    from services.compare import dispatch
    from tests.test_results_workbook_views import SolverConfig

    n, scale = solved
    if static_only:  # no load series at all: the figure comes from the static column
        monkeypatch.setattr(
            dispatch, "lp_scaled_load_frame", lambda *a, **k: pd.DataFrame()
        )
    out = dispatch._compute_dispatch_summary(n, [], False, True, cfg=SolverConfig())
    assert out.total_load_gwh.total == pytest.approx(
        50.0 * scale * HOURS * WEIGHT / 1e3
    )
    # The ore supply is no generation either; its cost stays in the OPEX.
    generation = out.model_dump()["dispatch_gwh_by_carrier"]
    assert set(generation) == {"gas"}
    assert out.opex_meur.total == pytest.approx(
        (50.0 * 45.0 + 300.0 * 2.0) * scale * HOURS * WEIGHT / 1e6
    )


def test_a_power_load_named_like_a_tonne_bus_stays_energy(solved):
    from services.results_workbook.overview import _energy_served
    from tests.test_results_workbook_views import _rdf

    n, scale = solved
    n = n.copy()
    n.add("Load", "ore_bus", bus="A", p_set=0.0)
    n.loads_t.p["ore_bus"] = 10.0 * scale
    served, _ = _energy_served(n, None, _rdf)
    assert served == pytest.approx(60.0 * scale * HOURS * WEIGHT)


@pytest.mark.parametrize("static_only", [False, True])
def test_the_comparisons_total_load_leaves_the_tonnes_out(
    solved, static_only, monkeypatch
):
    from services.compare import dispatch
    from tests.test_results_workbook_views import SolverConfig

    n, scale = solved
    if static_only:  # no load series at all: the figure comes from the static column
        monkeypatch.setattr(
            dispatch, "lp_scaled_load_frame", lambda *a, **k: pd.DataFrame()
        )
    out = dispatch._compute_dispatch_summary(n, [], False, True, cfg=SolverConfig())
    assert out.total_load_gwh.total == pytest.approx(
        50.0 * scale * HOURS * WEIGHT / 1e3
    )
    # The ore supply is no generation either; its cost stays in the OPEX.
    generation = out.model_dump()["dispatch_gwh_by_carrier"]
    assert set(generation) == {"gas"}
    assert out.opex_meur.total == pytest.approx(
        (50.0 * 45.0 + 300.0 * 2.0) * scale * HOURS * WEIGHT / 1e6
    )


def test_a_power_load_named_like_a_tonne_bus_stays_energy(solved):
    from services.results_workbook.overview import _energy_served
    from tests.test_results_workbook_views import _rdf

    n, scale = solved
    n = n.copy()
    n.add("Load", "ore_bus", bus="A", p_set=0.0)
    n.loads_t.p["ore_bus"] = 10.0 * scale
    served, _ = _energy_served(n, None, _rdf)
    assert served == pytest.approx(60.0 * scale * HOURS * WEIGHT)


def test_the_hubs_energy_cost_divides_by_energy_alone(solved):
    from services.adequacy.eh_report import served_energy_mwh_from_network

    n, scale = solved
    expected = 50.0 * scale * HOURS * WEIGHT
    assert served_energy_mwh_from_network(n) == pytest.approx(expected)
    n = n.copy()
    n.loads_t.p_set = pd.DataFrame(
        {"L": 50.0 * scale, "mill": 300.0 * scale}, index=n.snapshots
    )
    assert served_energy_mwh_from_network(n) == pytest.approx(expected)


@pytest.mark.parametrize("static_only", [False, True])
def test_the_scenario_cards_demand_leaves_the_tonnes_out(
    solved, static_only, monkeypatch, tmp_path
):
    from routers import compare

    n, scale = solved
    n.export_to_netcdf(tmp_path / "network.nc")
    if static_only:
        monkeypatch.setattr(
            compare, "lp_scaled_load_frame", lambda *a, **k: pd.DataFrame()
        )
    state = compare.get_compare_state(SimpleNamespace(name="p", directory=tmp_path))
    hours = (
        HOURS if static_only else HOURS * WEIGHT
    )  # the static fallback counts snapshots
    assert state.peak_demand_mw == pytest.approx(50.0 * scale)
    assert state.total_energy_mwh == pytest.approx(50.0 * scale * hours)
