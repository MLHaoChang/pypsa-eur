"""The hourly carbon-free share counts the site's ELECTRICITY: what an
electrolyser or another converter draws, in the hour it draws it, and never the
hydrogen, heat or ore it makes (`services/results/cfe_converters.py`). What a
fuel cell gives back is taken off once, as with a battery. The target's LP rows
and the reported score read the same terms."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.results.cfe_converters import (
    TooManyPaths,
    _electricity_per_unit,
    _storage_cost,
)
from services.results.cfe_score import _names, compute_cfe_score, definition
from services.solver import cfe_constraint as CC
from services.solver_service import SolverConfig
from tests.test_cfe_constraint import COMMERCIAL, _solve


def _site(hours: int = 2, **weights) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-06-01", periods=hours, freq="h"))
    for c, co2 in (("AC", 0.0), ("H2", 0.0), ("solar", 0.0), ("gas", 0.2)):
        n.add("Carrier", c, co2_emissions=co2)
    for b in ("grid", "site"):
        n.add("Bus", b, carrier="AC")
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=500.0, carrier="AC")
    n.add("Link", "export", bus0="site", bus1="grid", p_nom=500.0, carrier="AC")
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=100.0)
    n.add(
        "Generator",
        "grid_supply",
        bus="grid",
        carrier="gas",
        p_nom=500.0,
        marginal_cost=50.0,
    )
    return n


def _dispatch(n, *, gen=None, links=None, loads=None, stores=None):
    """Write a hand-made dispatch: ``links`` as p0, the other ports from it."""
    sns = n.snapshots
    n.generators_t.p = pd.DataFrame(
        {g: (gen or {}).get(g, 0.0) for g in n.generators.index}, index=sns, dtype=float
    )
    p0 = pd.DataFrame(
        {k: (links or {}).get(k, 0.0) for k in n.links.index}, index=sns, dtype=float
    )
    n.links_t.p0 = p0
    n.loads_t.p = pd.DataFrame(
        {x: (loads or {}).get(x, 0.0) for x in n.loads.index}, index=sns, dtype=float
    )
    if stores:
        n.stores_t.e = pd.DataFrame(stores, index=sns, dtype=float)
    return n


def _score(n, **commercial) -> dict:
    out = compute_cfe_score(n, SolverConfig(commercial={**COMMERCIAL, **commercial}))
    return {**out, **out["per_period"]["_"]}


def _electrolyser(n, name="electrolyser", eff=0.7, **kw):
    n.add(
        "Link",
        name,
        bus0="site",
        bus1="h2",
        efficiency=eff,
        p_nom=100.0,
        carrier="H2",
        **kw,
    )


def _fuel_cell(n, eff=0.5, **kw):
    n.add(
        "Link",
        "fuel_cell",
        bus0="h2",
        bus1="site",
        efficiency=eff,
        p_nom=100.0,
        carrier="H2",
        **kw,
    )


# ── hand cases ────────────────────────────────────────────────────────────


def test_the_electrolyser_s_draw_is_load_and_the_hydrogen_is_not():
    """10 MW of load and 20 MW of electrolyser in both hours; 30 MW of sun in
    the first: 30 of 60 MWh. The 28 MWh of hydrogen sold do not count."""
    n = _site()
    _electrolyser(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    n.add("Load", "h2_sale", bus="h2", p_set=14.0)
    _dispatch(
        n,
        gen={"pv": [30.0, 0.0], "grid_supply": [0.0, 30.0]},
        links={"electrolyser": 20.0, "import": [0.0, 30.0]},
        loads={"mill": 10.0, "h2_sale": 14.0},
    )
    got = _score(n)
    assert got["score"] == pytest.approx(0.5)
    assert got["load_mwh"] == pytest.approx(60.0) and got[
        "converter_draw_mwh"
    ] == pytest.approx(40.0)
    assert got["site_loads"] == ["mill"]
    assert got["words"] == [
        "Counts the electricity “electrolyser” drew, in the hour it was drawn.",
        "“h2_sale” is not electricity, so it is not counted as load.",
    ]


def test_sun_kept_as_hydrogen_for_the_night_is_not_carbon_free_supply():
    """10 MWh drawn under the sun make 7 MWh of hydrogen and 3.5 MWh of load at
    night: 13.5 MWh used, 10 matched, 10 came back: 0 of 3.5 MWh, as with a battery."""
    n = _site()
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(
        n,
        gen={"pv": [10.0, 0.0]},
        links={"electrolyser": [10.0, 0.0], "fuel_cell": [0.0, 7.0]},
        loads={"mill": [0.0, 3.5]},
    )
    got = _score(n)
    assert got["returned_mwh"] == pytest.approx(10.0)
    assert got["load_mwh"] == pytest.approx(3.5)
    assert got["score"] == pytest.approx(0.0, abs=1e-12)
    assert got["words"][1] == (
        "10 MWh went into energy that “fuel_cell” turned back into electricity; it is counted once, when it is used."
    )


def test_only_the_part_that_came_back_is_taken_off():
    """30 MWh drawn under the sun, a third of it for the fuel cell: (30 − 10) / (33.5 − 10)."""
    n = _site()
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=1.0)
    n.add("Load", "h2_sale", bus="h2", p_set=7.0)
    _dispatch(
        n,
        gen={"pv": [30.0, 0.0]},
        links={"electrolyser": [30.0, 0.0], "fuel_cell": [0.0, 7.0]},
        loads={"mill": [0.0, 3.5], "h2_sale": 7.0},
    )
    assert _score(n)["score"] == pytest.approx(20.0 / 23.5)


def test_export_contract_and_grid_share_against_the_electrolyser_s_draw():
    """One hour by hand. Load 10 + electrolyser 40 = 50. On site 30 sun and 10
    gas, 8 exported: 30 − 8·¾ = 24 clean. A wind contract gives 5, 18 of import
    at 50 % clean 9: 38 of 50."""
    from services.commercial import settlement_inputs as SI
    from tests.test_cfe_constraint import REF

    n = _site(1)
    _electrolyser(n)
    n.add("Generator", "engine", bus="site", carrier="gas", p_nom=50.0)
    n.add("Generator", "wind_farm", bus="grid", carrier="solar", p_nom=50.0)
    n.add("Load", "mill", bus="site", p_set=10.0)
    SI.write_reference_series(n, {SI.CFE_COLUMN: ([0.5], REF)}, frame=SI.CFE_ATTR)
    _dispatch(
        n,
        gen={"pv": 30.0, "engine": 10.0, "wind_farm": 5.0},
        links={"electrolyser": 40.0, "export": 8.0, "import": 18.0},
        loads={"mill": 10.0},
    )
    ppa = {
        "type": "ppa",
        "id": "w",
        "kind": "pay_as_produced",
        "seller": "Wind BV",
        "buyer": "site",
        "asset_ids": ["wind_farm"],
        "price": 40.0,
        "tenor_years": 10,
    }
    got = _score(n, contracts=[ppa], grid_cfe_share_ref=REF)
    assert got["clean_mwh"] == pytest.approx(24.0 + 5.0 + 9.0)
    assert got["score"] == pytest.approx(38.0 / 50.0)


def test_the_way_back_counts_every_step_at_its_lowest_efficiency():
    """Two electrolysers (0.8 and 0.5), a compressor (0.9, with 0.1 MW of power
    per MW) and a hydrogen StorageUnit (0.9 in, 0.8 out) before the fuel cell."""
    n = _site()
    _electrolyser(n, eff=0.8)
    _electrolyser(n, "old", eff=0.5)
    n.add("Bus", "high", carrier="H2")
    n.add(
        "Link",
        "compressor",
        bus0="h2",
        bus1="high",
        bus2="site",
        efficiency=0.9,
        efficiency2=-0.1,
        p_nom=50.0,
    )
    n.add(
        "StorageUnit",
        "tank",
        bus="high",
        efficiency_store=0.9,
        efficiency_dispatch=0.8,
        p_nom=10.0,
    )
    n.add("Link", "fuel_cell", bus0="high", bus1="site", efficiency=0.5, p_nom=100.0)
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(
        n,
        gen={"pv": [100.0, 0.0]},
        links={
            "electrolyser": [60.0, 0.0],
            "compressor": [10.0, 0.0],
            "fuel_cell": [0.0, 2.0],
        },
        loads={"mill": 1.0},
    )
    got = _score(n)
    assert got["returned_mwh"] == pytest.approx(
        2.0 * (1 / 0.5 + 0.1) / 0.9 / (0.9 * 0.8)
    )
    assert got["converter_draw_mwh"] == pytest.approx(60.0 + 1.0)


def test_no_loop_in_the_way_back():
    ways = [
        (1.0, {}, {"a": 0.5}),
        (0.0, {"a": 1.0}, {"b": 0.5}),
        (0.0, {"b": 1.0}, {"a": 0.5}),
    ]
    assert _electricity_per_unit(ways, {}) == {"a": 2.0, "b": 4.0}


def test_what_comes_back_is_at_most_what_was_drawn_and_no_use_has_no_share():
    """A store that starts full: the fuel cell burns more than was made."""
    n = _site()
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(
        n,
        gen={"pv": [7.0, 0.0]},
        links={"electrolyser": [7.0, 0.0], "fuel_cell": [0.0, 20.0]},
        loads={"mill": [0.0, 10.0]},
    )
    got = _score(n)
    assert got["returned_mwh"] == pytest.approx(7.0) and got[
        "load_mwh"
    ] == pytest.approx(10.0)
    n.loads_t.p.loc[:, "mill"] = 0.0
    got = _score(n)
    assert got["score"] is None and "no_site_load:_" in got["flags"]


def test_a_link_that_runs_both_ways_draws_and_gives_back():
    n = _site()
    _electrolyser(n, "both_ways", eff=0.5, p_min_pu=-1.0)
    n.add("Load", "mill", bus="site", p_set=1.0)
    n.add("Load", "h2_sale", bus="h2", p_set=1.0)
    # Backwards it takes 0.5 × 8 = 4 MW of hydrogen, made from 8 MWh of power, and gives 8 MW.
    _dispatch(
        n,
        gen={"pv": [20.0, 0.0]},
        links={"both_ways": [20.0, -8.0]},
        loads={"mill": [0.0, 8.0], "h2_sale": 3.0},
    )
    got = _score(n)
    assert (got["converter_draw_mwh"], got["returned_mwh"]) == pytest.approx(
        (20.0, 8.0)
    )
    assert got["score"] == pytest.approx(12.0 / 20.0)


def test_heat_from_power_and_from_gas():
    """The heat pump's power counts, the gas boiler and the heat load do not."""
    n = _site(1)
    for b, c in (("heat", "heat"), ("gas", "gas")):
        n.add("Bus", b, carrier=c)
    n.add("Generator", "gas_supply", bus="gas", carrier="gas", p_nom=100.0)
    n.add("Link", "heat_pump", bus0="site", bus1="heat", efficiency=3.0, p_nom=10.0)
    n.add("Link", "boiler", bus0="gas", bus1="heat", efficiency=0.9, p_nom=10.0)
    n.add(
        "Link",
        "engine",
        bus0="gas",
        bus1="site",
        bus2="heat",
        efficiency=0.4,
        efficiency2=0.4,
        p_nom=10.0,
    )
    n.add("Load", "district", bus="heat", p_set=10.0)
    _dispatch(
        n,
        gen={"pv": 1.0},
        links={"heat_pump": 2.0, "boiler": 5.0, "engine": 2.5},
        loads={"district": 10.0},
    )
    got = _score(n)
    assert got["load_mwh"] == pytest.approx(2.0) and got["score"] == pytest.approx(0.5)
    assert got["returned_mwh"] == 0.0
    assert (
        got["words"][0]
        == "Counts the electricity “heat_pump” drew, in the hour it was drawn."
    )


def test_a_fuel_cell_on_bought_and_made_hydrogen_counts_its_whole_input_and_says_so():
    n = _site()
    _electrolyser(n, eff=0.5)
    _fuel_cell(n)
    n.add("Generator", "tanker", bus="h2", carrier="H2", p_nom=10.0)
    n.add("Load", "mill", bus="site", p_set=1.0)
    n.add("Store", "tank", bus="h2", e_nom=50.0, e_cyclic=True, standing_loss=0.01)
    _dispatch(
        n,
        gen={"pv": [20.0, 0.0], "tanker": [2.0, 0.0]},
        links={"electrolyser": [20.0, 0.0], "fuel_cell": [0.0, 4.0]},
        loads={"mill": 2.0},
    )
    got = _score(n)
    assert got["returned_mwh"] == pytest.approx(8.0)
    assert (
        "“fuel_cell” also burnt fuel; all of its input is counted as made from the site's electricity."
        in got["words"]
    )
    assert "What “tank” lost while standing is not taken off." in got["words"]


@pytest.mark.parametrize("cyclic, left", [(False, 4.0), (True, 0.0)])
def test_power_whose_product_is_thrown_away_or_left_over_is_named(cyclic, left):
    """2 MWh of hydrogen vented and 1 MWh more in the store than at the start,
    at 0.5: 4 + 2 MWh of power. Each row stands for 10 h of a year."""
    n = _site()
    n.snapshot_weightings.loc[:, "objective"] = 10.0
    _electrolyser(n, eff=0.5)
    n.add("Generator", "vent", bus="h2", p_min_pu=-1.0, p_max_pu=0.0, p_nom=10.0)
    n.add("Store", "tank", bus="h2", e_nom=50.0, e_initial=3.0, e_cyclic=cyclic)
    _dispatch(
        n,
        gen={"pv": 5.0, "vent": [-2.0, 0.0]},
        links={"electrolyser": [5.0, 1.0]},
        stores={"tank": [3.0, 5.0]},
    )
    got = _score(n)
    assert got["not_used_mwh"] == pytest.approx(10.0 * (4.0 + left))
    assert got["words"][-1] == (
        f"{10 * (4 + left):,.0f} MWh of the electricity counted made something that was thrown away "
        "or is still in a store at the end."
    )


def test_two_periods_keep_their_own_figures_and_name_the_larger():
    """2030: 2 MWh vented and 1 more in the store, 2035: 1 more; the store carries over."""
    n = _site()
    _electrolyser(n, eff=0.5)
    n.add("Generator", "vent", bus="h2", p_min_pu=-1.0, p_max_pu=0.0, p_nom=10.0)
    n.add("Store", "tank", bus="h2", e_nom=50.0, e_initial=3.0)
    n.set_investment_periods([2030, 2035])
    _dispatch(
        n,
        gen={"pv": 5.0, "vent": [-2.0, 0.0, 0.0, 0.0]},
        links={"electrolyser": 5.0},
        stores={"tank": [3.0, 4.0, 4.0, 5.0]},
    )
    out = compute_cfe_score(n, SolverConfig(commercial=COMMERCIAL))
    got = {k: v["not_used_mwh"] for k, v in out["per_period"].items()}
    assert got == pytest.approx({"2030": 4.0 + 2.0, "2035": 2.0})
    assert out["words"][-1].startswith(
        "Up to 6 MWh a year of the electricity counted made something"
    )
    n.stores["e_initial_per_period"] = True  # each period starts at 3 again
    out = compute_cfe_score(n, SolverConfig(commercial=COMMERCIAL))
    assert out["per_period"]["2035"]["not_used_mwh"] == pytest.approx(4.0)


def test_a_battery_in_either_form_is_no_load_and_is_named():
    """The split battery's own charger and discharger are not converters."""
    n = _site(1)
    n.add("Bus", "cells", carrier="battery")
    n.add("Link", "charger", bus0="site", bus1="cells", efficiency=0.9, p_nom=10.0)
    n.add("Link", "discharger", bus0="cells", bus1="site", efficiency=0.9, p_nom=10.0)
    n.add("Store", "bess", bus="cells", e_nom=20.0)
    n.stores["min_hours"], n.stores["charger"], n.stores["discharger"] = (
        2.0,
        "charger",
        "discharger",
    )
    n.add("Load", "mill", bus="site", p_set=10.0)
    _dispatch(n, gen={"pv": 20.0}, links={"charger": 10.0}, loads={"mill": 10.0})
    got = _score(n)
    assert got["load_mwh"] == pytest.approx(10.0) and got["converter_draw_mwh"] == 0.0
    assert got["words"] == ["Electricity from a battery is not counted as carbon-free."]


def test_a_converter_without_a_dispatch_leaves_the_share_open():
    n = _site()
    _electrolyser(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    _dispatch(
        n, gen={"pv": 10.0}, links={"electrolyser": [1.0, np.nan]}, loads={"mill": 10.0}
    )
    got = _score(n)
    assert got["score"] is None and "load_not_established:electrolyser" in got["flags"]


def test_an_efficiency_that_is_no_number_leaves_the_share_open_and_refuses_the_target():
    n = _hub()
    n.optimize.create_model()
    n.links["bus2"], n.links["efficiency2"] = "", 1.0
    n.links.loc["electrolyser", ["bus2", "efficiency2"]] = ["site", np.nan]
    with pytest.raises(
        CC.CfeShareRefusal, match="“electrolyser” is not a number.*so what it draws"
    ) as refused:
        CC._build(n, n.snapshots, 0.5, SolverConfig(commercial=COMMERCIAL), None)
    assert refused.value.code == CC.LOAD_UNKNOWN
    _dispatch(n, gen={"pv": 5.0}, links={"electrolyser": 1.0}, loads={"mill": 1.0})
    assert _score(n)["score"] is None


def test_each_hour_s_weight_counts_draw_load_and_what_came_back():
    """The dark hour stands for 3 h, the sunny one for 5: 50 MWh drawn under the
    sun, 3 × 7 MWh of hydrogen burnt (30 MWh of power) for 3 × 3.5 MWh of load."""
    n = _site()
    n.snapshot_weightings.loc[:, "objective"] = [5.0, 3.0]
    _electrolyser(n)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(
        n,
        gen={"pv": [10.0, 0.0]},
        links={"electrolyser": [10.0, 0.0], "fuel_cell": [0.0, 7.0]},
        loads={"mill": [0.0, 3.5]},
    )
    got = _score(n)
    assert (got["converter_draw_mwh"], got["returned_mwh"]) == pytest.approx(
        (50.0, 30.0)
    )
    assert got["load_mwh"] == pytest.approx(50.0 + 10.5 - 30.0)
    assert got["score"] == pytest.approx(20.0 / 30.5)


def test_the_way_back_through_a_two_way_pipe_and_a_second_input():
    """Hydrogen made at "high" (2 MWh of power per MWh) reaches "h2" backwards
    through a pipe that takes 0.1 of power forwards only; ammonia takes 0.2 of
    it and 1 of power per 0.5 made."""
    n = _site(1)
    n.add("Bus", "high", carrier="H2")
    n.add("Bus", "nh3", carrier="NH3")
    n.add("Link", "electrolyser", bus0="site", bus1="high", efficiency=0.5, p_nom=1.0)
    n.add(
        "Link",
        "pipe",
        bus0="h2",
        bus1="high",
        bus2="site",
        efficiency=1.0,
        efficiency2=-0.1,
        p_min_pu=-1.0,
        p_nom=1.0,
    )
    n.add(
        "Link",
        "synthesis",
        bus0="site",
        bus1="nh3",
        bus2="h2",
        efficiency=0.5,
        efficiency2=-0.2,
        p_nom=1.0,
    )
    d = definition(n, CC._commercial(SolverConfig(commercial=COMMERCIAL)))
    assert d.converters.product == pytest.approx(
        {"high": 2.0, "h2": 2.0, "nh3": (1.0 + 0.2 * 2.0) / 0.5}
    )


def test_the_words_name_what_draws_and_the_store_that_leaks():
    """A fuel cell that can run backwards draws; one with no output in an hour
    does not. A leak counts only where the site's own product is kept."""
    n = _site()
    _electrolyser(n)
    _fuel_cell(n, eff=[0.0, 0.5])
    n.add("Bus", "gas", carrier="gas")
    n.add("Store", "tight", bus="h2", e_nom=9.0)
    n.add("Store", "gas_tank", bus="gas", e_nom=9.0, standing_loss=0.01)
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(
        n,
        gen={"pv": [10.0, 0.0]},
        links={"electrolyser": [10.0, 0.0], "fuel_cell": [0.0, 7.0]},
        loads={"mill": [0.0, 3.5]},
        stores={"tight": [7.0, 0.0], "gas_tank": [1.0, 2.0]},
    )
    got = _score(n)
    assert (
        got["words"][0]
        == "Counts the electricity “electrolyser” drew, in the hour it was drawn."
    )
    assert not [w for w in got["words"] if "while standing" in w]
    assert got["not_used_mwh"] == 0.0
    n.stores.at["tight", "standing_loss"] = 0.01
    assert "What “tight” lost while standing is not taken off." in _score(n)["words"]
    n.links.at["fuel_cell", "p_min_pu"] = -1.0
    assert "“electrolyser” and “fuel_cell” drew" in _score(n)["words"][0]


def test_a_converter_without_a_result_column_leaves_the_share_open():
    n = _site()
    _electrolyser(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    _dispatch(n, gen={"pv": 10.0}, loads={"mill": 10.0})
    n.links_t.p0 = n.links_t.p0[["import"]]
    got = _score(n)
    assert got["score"] is None and "load_not_established:electrolyser" in got["flags"]


def test_a_wholly_empty_link_table_reads_every_converter_as_idle():
    """A save leaves out a table of zeros (`test_cfe_hourly` reopens a solved one)."""
    n = _site()
    _electrolyser(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    _dispatch(n, gen={"pv": 10.0}, loads={"mill": 10.0})
    n.links_t.p0 = n.links_t.p0[[]]
    got = _score(n)
    assert got["score"] == pytest.approx(1.0) and got["converter_draw_mwh"] == 0.0
    assert not [f for f in got["flags"] if f.startswith("load_not_established")]


def test_an_hourly_efficiency_counts_each_way_at_its_dearest_hour():
    """0.5 then 0.8: the 4 MWh burnt may be 8 MWh of power. (50 − 8) of (60 − 8) MWh.
    A mill on that hydrogen takes 0.1 then 0.3 of it, and 1 then 2 of power, per 0.5 then 0.25 made."""
    n = _site()
    _electrolyser(n, eff=[0.5, 0.8])
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=10.0)
    _dispatch(
        n,
        gen={"pv": [50.0, 0.0]},
        links={"electrolyser": [40.0, 0.0], "fuel_cell": [0.0, 4.0]},
        loads={"mill": 10.0},
    )
    got = _score(n)
    assert got["returned_mwh"] == pytest.approx(8.0)
    assert got["score"] == pytest.approx(42.0 / 52.0)

    n.add("Bus", ["iron", "iron_ore"], carrier="iron")
    n.add(
        "Link",
        "furnace",
        bus0="iron_ore",
        bus1="iron",
        bus2="h2",
        bus3="site",
        efficiency=[0.5, 0.25],
        efficiency2=[-0.1, -0.3],
        efficiency3=[-1.0, -2.0],
        p_nom=1.0,
    )
    d = definition(n, CC._commercial(SolverConfig(commercial=COMMERCIAL)))
    assert d.converters.product["iron"] == pytest.approx((2.0 + 0.3 * 2.0) / 0.25)


def test_a_mesh_of_two_way_pipes_ends_and_leaves_the_share_open():
    """Ten hydrogen buses, each joined to every other: too many ways round to follow."""
    import time

    n = _hub()
    buses = [f"p{i}" for i in range(9)]
    for b in buses:
        n.add("Bus", b, carrier="H2")
    buses.append("h2")
    for i, a in enumerate(buses):
        for b in buses[i + 1 :]:
            n.add("Link", f"{a}-{b}", bus0=a, bus1=b, p_nom=1.0, p_min_pu=-1.0)
    _dispatch(n, gen={"pv": 5.0}, links={"electrolyser": 1.0}, loads={"mill": 1.0})
    before = time.monotonic()
    got = _score(n)
    assert time.monotonic() - before < 10.0
    assert got["score"] is None and "converter_paths_not_followed" in got["flags"]
    assert got["words"][0].startswith("“p0-p1”, “p0-p2”, ")
    n.optimize.create_model()
    with pytest.raises(CC.CfeShareRefusal, match="and 40 more join too many") as no:
        CC._build(n, n.snapshots, 0.5, SolverConfig(commercial=COMMERCIAL), None)
    assert no.value.code == CC.CONVERTER_PATHS


def _row(buses: int) -> list:
    """An electrolyser into the first of ``buses``, each feeding the next without loss."""
    first = (1.0, {}, {"h0": 0.5})
    return [first] + [
        (0.0, {f"h{i}": 1.0}, {f"h{i + 1}": 1.0}) for i in range(buses - 1)
    ]


def test_a_long_row_of_product_buses_is_refused_and_a_short_one_followed():
    """1,500 in a row ran into Python's limit on nested calls: the page answered 500."""
    assert _electricity_per_unit(_row(100), {})["h99"] == pytest.approx(2.0)
    with pytest.raises(TooManyPaths):
        _electricity_per_unit(_row(1500), {})


def test_a_dense_mesh_is_given_up_in_time():
    """Every link looked at counts: 60 buses joined to each other took 17 s."""
    import time

    buses = range(60)
    ways = [(1.0, {a: 1.0}, {b: 1.0}) for a in buses for b in buses if a != b]
    before = time.monotonic()
    with pytest.raises(TooManyPaths):
        _electricity_per_unit(ways, {})
    assert time.monotonic() - before < 2.0


def test_a_converter_that_makes_nothing_has_no_way_back():
    n = _site()
    _electrolyser(n, eff=0.0)
    d = definition(n, CC._commercial(SolverConfig(commercial=COMMERCIAL)))
    assert d.converters.product == {} and list(d.converters.electric) == [
        "electrolyser"
    ]


def test_a_lossy_feeder_is_no_converter():
    n = _site(1)
    n.add("Bus", "hall", carrier="AC")
    n.add("Link", "feeder", bus0="site", bus1="hall", efficiency=0.9, p_nom=20.0)
    n.add("Load", "mill", bus="hall", p_set=9.0)
    _dispatch(n, gen={"pv": 10.0}, links={"feeder": 10.0}, loads={"mill": 9.0})
    got = _score(n)
    assert got["load_mwh"] == pytest.approx(9.0) and got["words"] == []


def test_a_storage_unit_that_never_gives_back_leaves_the_way_back_alone():
    n = _site(1)
    n.add("StorageUnit", "sink", bus="h2", efficiency_dispatch=0.0, p_nom=1.0)
    assert _storage_cost(n) == {}


def test_a_link_without_an_electric_port_is_no_converter():
    """A gas boiler changes neither the share nor the target's rows, so a plan with one stays current."""
    from services.solver import solve_rules as R

    n = _site(1)
    for b, c in (("gas", "gas"), ("heat", "heat")):
        n.add("Bus", b, carrier=c)
    n.add("Link", "boiler", bus0="gas", bus1="heat", efficiency=0.9, p_nom=1.0)
    n.add(
        "Link",
        "engine_feed",
        bus0="site",
        bus1="gas",
        efficiency=1.0,
        p_nom=1.0,
        active=False,
    )
    n.add("Load", "mill", bus="site", p_set=1.0)
    cfg = SolverConfig(commercial=COMMERCIAL, min_cfe_share=0.5)
    assert definition(n, CC._commercial(cfg)).converters.electric == {}
    assert R.outdated(n, cfg) == ()


def test_power_a_link_from_outside_takes_on_site_counts():
    """A compressor on hydrogen delivered from outside: 0.5 MW of site power per MW."""
    n = _site(1)
    n.add("Bus", "pipeline", carrier="H2")
    n.add(
        "Link",
        "compressor",
        bus0="pipeline",
        bus1="h2",
        bus2="site",
        efficiency=1.0,
        efficiency2=-0.5,
        p_nom=9.0,
    )
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(n, gen={"pv": 2.0}, links={"compressor": 2.0}, loads={"mill": 1.0})
    assert _score(n)["load_mwh"] == pytest.approx(2.0)


def test_an_inactive_converter_is_not_one():
    n = _site(1)
    _electrolyser(n, active=False)
    n.add("Load", "mill", bus="site", p_set=1.0)
    _dispatch(n, gen={"pv": 1.0}, loads={"mill": 1.0})
    assert _score(n)["words"] == []


def test_names_stop_at_five():
    assert _names(["a"]) == "“a”"
    assert _names(["a", "b"]) == "“a” and “b”"
    assert _names(list("abcdefg")) == "“a”, “b”, “c”, “d”, “e” and 2 more"


# ── the target ────────────────────────────────────────────────────────────


def _hub(*, seed: int | None = None) -> pypsa.Network:
    """A day: sun and grid, a mill, hydrogen sold round the clock from a store,
    a fuel cell. With a seed, sizes, efficiencies, export and contract vary."""
    r = np.random.default_rng(seed)
    v = (
        (lambda lo, hi: float(r.uniform(lo, hi)))
        if seed is not None
        else (lambda lo, hi: (lo + hi) / 2)
    )
    n = _site(24)
    sun = np.clip(np.sin((np.arange(24) - 6) / 12 * np.pi), 0, None)
    n.remove("Generator", "pv")
    n.add(
        "Generator",
        "pv",
        bus="site",
        carrier="solar",
        p_nom_extendable=True,
        p_nom_max=1000.0,
        capital_cost=v(400_000, 900_000),
        p_max_pu=pd.Series(sun, index=n.snapshots),
    )
    n.add(
        "Generator",
        "engine",
        bus="site",
        carrier="gas",
        p_nom=v(0, 5),
        marginal_cost=v(20, 80),
    )
    n.add(
        "Generator",
        "wind_farm",
        bus="grid",
        carrier="solar",
        p_nom=v(0, 5),
        marginal_cost=0.0,
    )
    n.add("Load", "town", bus="grid", p_set=v(5, 20))
    _electrolyser(
        n,
        eff=v(0.5, 0.8),
        p_nom_extendable=True,
        p_nom_max=500.0,
        capital_cost=v(5_000, 40_000),
    )
    _fuel_cell(n, eff=v(0.4, 0.6))
    n.add(
        "Store",
        "tank",
        bus="h2",
        e_nom=v(200, 600),
        e_cyclic=True,
        standing_loss=v(0, 0.01),
    )
    n.add(
        "StorageUnit",
        "bess",
        bus="site",
        p_nom=v(0, 3),
        max_hours=2.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
        cyclic_state_of_charge=True,
    )
    n.add("Load", "mill", bus="site", p_set=v(2, 10))
    n.add("Load", "h2_sale", bus="h2", p_set=v(1, 5))
    return n


def test_a_binding_target_is_the_reported_share():
    n = _hub()
    n.remove("Link", "export")
    n.generators.at["pv", "capital_cost"] = (
        500_000.0  # dear: free, the site buys little of it
    )
    assert _score_of(n, None, export_link=None) < 0.6
    assert _score_of(n, 0.6, export_link=None) == pytest.approx(0.6, abs=1e-6)


def _score_of(n, target, **commercial) -> float:
    com = {**COMMERCIAL, **commercial}
    status, condition, log = _solve(
        n, commercial=com, **({} if target is None else {"min_cfe_share": target})
    )
    assert (status, condition) == ("ok", "optimal"), log[-5:]
    return _score(n, **commercial)["score"]


@pytest.mark.parametrize("seed", range(12))
def test_the_reported_share_never_falls_below_the_target(seed):
    """Random sites with export, a contract, a grid share, a store, a battery and a fuel cell."""
    from services.commercial import settlement_inputs as SI
    from tests.test_cfe_constraint import REF

    n = _hub(seed=seed)
    n.links.at["import", "p_nom"] = (
        5.0  # less than the night asks, so the fuel cell runs on many of them
    )
    share = np.random.default_rng(100 + seed).uniform(0, 0.4, 24)
    SI.write_reference_series(n, {SI.CFE_COLUMN: (share, REF)}, frame=SI.CFE_ATTR)
    ppa = {
        "type": "ppa",
        "id": "w",
        "kind": "pay_as_produced",
        "seller": "Wind BV",
        "buyer": "site",
        "asset_ids": ["wind_farm"],
        "price": 40.0,
        "tenor_years": 10,
    }
    target = 0.4 + 0.02 * seed
    assert (
        _score_of(n, target, contracts=[ppa], grid_cfe_share_ref=REF) >= target - 1e-6
    )


def test_the_target_takes_off_what_a_fuel_cell_gave_back():
    """No sun at night and no import then: the fuel cell must run, and its way
    round leaves both sums in the rows as in the score."""
    n = _hub()
    n.generators.at["pv", "capital_cost"] = 500_000.0
    n.generators.at["engine", "p_nom"] = 3.0
    n.remove("Link", "export")
    n.links.at["import", "p_nom"] = 1e-3
    n.stores.at["tank", "e_nom"] = 500.0
    got = _score_of(n, 0.6, export_link=None)
    assert _score(n, export_link=None)["returned_mwh"] > 1.0
    assert got == pytest.approx(0.6, abs=1e-6)


def test_the_target_holds_on_a_site_whose_only_load_is_an_electrolyser():
    n = _hub()
    n.remove("Load", "mill")
    n.remove("Link", "export")
    n.generators.at["pv", "capital_cost"] = 500_000.0
    assert _score_of(n, None, export_link=None) < 0.6
    assert _score_of(n, 0.6, export_link=None) >= 0.6 - 1e-6


def test_a_two_way_converter_refuses_the_target_by_name():
    n = _hub()
    n.links.at["electrolyser", "p_min_pu"] = -1.0
    status, condition, log = _solve(n, min_cfe_share=0.5)
    assert status != "ok"
    assert any(
        "“electrolyser” runs both ways: what it draws" in x for x in [condition, *log]
    )


def test_the_messages_name_several_links_in_the_plural():
    n = _hub()
    _electrolyser(n, "second", p_min_pu=-1.0)
    n.links.at["electrolyser", "p_min_pu"] = -1.0
    n.optimize.create_model()
    cfg = SolverConfig(commercial=COMMERCIAL, min_cfe_share=0.5)
    with pytest.raises(CC.CfeShareRefusal) as refused:
        CC._build(n, n.snapshots, 0.5, cfg, None)
    assert str(refused.value) == (
        "Carbon-free energy target: the target of 50 % cannot be written while “electrolyser” and “second” run both "
        "ways: what they draw and what they give back cannot be told apart. Model each as two links, or unset the "
        "target."
    )
    draws = {"target": 0.5, "demand": {None: 1.0}, "draws": list("abcdefg")}
    setattr(n, CC._BUILT, draws)
    assert (
        "what “a”, “b”, “c”, “d”, “e” and 2 more draw. Lower"
        in CC.infeasibility_lines(n, cfg)[0]
    )


def test_the_share_row_weighs_its_own_period_s_draw_and_way_back():
    """Two periods, hours that stand for 5 and 3: the row of 2030 takes off f × w × the draw
    and (1 − f) × w × the way back of 2030's hours, and nothing of 2035's."""
    f = 0.6
    n = _site()
    n.snapshot_weightings.loc[:, "objective"] = [5.0, 3.0]
    _electrolyser(n, eff=0.5)
    _fuel_cell(n)
    n.add("Load", "mill", bus="site", p_set=1.0)
    n.set_investment_periods([2030, 2035])
    n.optimize.create_model(multi_investment_periods=True)
    built = CC._build(n, n.snapshots, f, SolverConfig(commercial=COMMERCIAL), None)
    assert built["draws"] == ["electrolyser"]  # the fuel cell only gives
    m = n.model
    row = m.constraints[CC.row_name(2030)].flat
    held = dict(zip(row["vars"], row["coeffs"]))
    p = m.variables["Link-p"].labels.to_pandas()
    p = p if "electrolyser" in p.columns else p.T
    want = {"electrolyser": -f, "fuel_cell": -(1 - f) * 2.0}
    for link, per_mw in want.items():
        got = [held.get(v, 0.0) for v in p[link]]
        assert got == pytest.approx([5.0 * per_mw, 3.0 * per_mw, 0.0, 0.0])


def test_an_unreachable_target_names_what_draws():
    n = _hub()
    n.generators["p_nom_extendable"] = False
    n.generators.loc[["pv", "wind_farm"], "p_nom"] = 1e-3
    status, condition, _ = _solve(n, min_cfe_share=0.5)
    assert "infeasible" in f"{status} {condition}"
    cfg = SolverConfig(commercial=COMMERCIAL, min_cfe_share=0.5)
    setattr(
        n,
        CC._BUILT,
        {"target": 0.5, "demand": {None: 144.0}, "draws": ["electrolyser"]},
    )
    assert CC.infeasibility_lines(n, cfg) == [
        "Carbon-free energy target: 50 % hourly-matched carbon-free energy (row min_cfe_share) could not be met for "
        "the site's 144 MWh of load and what “electrolyser” draws. Lower the target, or add carbon-free supply that "
        "runs in the hours the site uses it."
    ]


def test_a_plan_made_with_the_old_target_reads_out_of_date():
    from services.solver import solve_rules as R

    on, off = (
        SolverConfig(commercial=COMMERCIAL, min_cfe_share=f) for f in (0.5, None)
    )
    hub, plain = _hub(), _site(1)
    plain.add("Load", "mill", bus="site", p_set=1.0)
    assert R.outdated(hub, on) == ("clean_energy_converter",)
    assert R.outdated(hub, off) == () and R.outdated(plain, on) == ()
    assert R.outdated(hub, SolverConfig(min_cfe_share=0.5)) == ()
    # A load of hydrogen alone changed the rows too, also behind a pipe that is off (E1-55).
    plain.add("Link", "pipe", bus0="site", bus1="h2", p_nom=1.0, active=False)
    plain.add("Load", "h2_sale", bus="h2", p_set=1.0)
    assert R.outdated(plain, on) == ("site_boundary",)
    # So did a converter alone.
    plain.remove("Load", "h2_sale")
    assert R.outdated(plain, on) == ()
    plain.links.at["pipe", "active"] = True
    assert R.outdated(plain, on) == ("clean_energy_converter",)
    status, _, _ = _solve(hub, min_cfe_share=0.4)
    assert status == "ok" and R.outdated(hub, on) == ()
