# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E5-34: a fuel unit's CO2 is the carrier's t per MWh of fuel over the unit's efficiency. Every template's gensets state
one, and a figure that counts a unit without one says so by name."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest
from project_templates import eh_site, eh_templates
from services.compare.emissions import _compute_emissions_summary
from services.fuel_efficiency import efficiency_note, fuel_units_without_efficiency
from services.results.emissions import compute_emissions
from services.validation_service import _check_fuel_efficiency

#: t CO2 per MWh of fuel (the templates' carriers) and the library's efficiency.
FUEL = {"gas": 0.20, "diesel": 0.27}


def _emissions(n):
    def frame(net, component, attr, _source):
        return getattr(getattr(net, component), attr)

    return compute_emissions(n, "lopf", result_df=frame)


def _run_at_full_load(n):
    n.generators_t.p = pd.DataFrame(1.0, index=n.snapshots, columns=n.generators.index)
    return n


def _fuel_units(n):
    return n.generators[n.generators.carrier.isin(FUEL)]


@pytest.mark.parametrize("template_id", sorted(eh_templates.BUILDERS))
def test_every_template_states_the_efficiency_of_its_fuel_units(template_id):
    assert fuel_units_without_efficiency(eh_templates.BUILDERS[template_id]()) == []


@pytest.mark.parametrize("site_type", eh_site.SITE_TYPES)
def test_every_site_type_states_it_too(site_type):
    n = eh_site.build_eh_site({"site_type": site_type})
    assert len(_fuel_units(n)) and fuel_units_without_efficiency(n) == []


def _built():
    yield eh_templates.BUILDERS["eh_microgrid"](), "diesel-genset"
    yield eh_templates.BUILDERS["eh_microgrid_staged"](), "diesel-genset"
    yield eh_site.build_eh_site({"site_type": "industrial"}), "gas-genset"
    yield eh_site.build_eh_site({"site_type": "hospital"}), "diesel-genset"


def test_standing_and_new_units_emit_the_fuels_co2_over_the_librarys_efficiency():
    for n, technology in _built():
        units = _fuel_units(n)
        efficiency = eh_templates._pack_efficiency(technology)
        assert efficiency == {"diesel-genset": 0.35, "gas-genset": 0.48}[technology]
        assert units.p_nom_extendable.nunique() == 2  # both kinds are there
        assert units.efficiency.tolist() == pytest.approx([efficiency] * len(units))
        rows = {r["name"]: r for r in _emissions(_run_at_full_load(n))["by_generator"]}
        for name, unit in units.iterrows():
            assert rows[name]["intensity_tCO2_per_MWh_out"] == pytest.approx(
                FUEL[unit.carrier] / efficiency
            )


def test_the_running_cost_is_untouched():
    n = eh_templates.BUILDERS["eh_microgrid"]()
    assert set(_fuel_units(n).marginal_cost) == {260.0}


@pytest.mark.parametrize("template_id", ["eh_microgrid", "eh_microgrid_staged"])
def test_the_ledger_says_that_the_efficiency_is_assumed(template_id):
    (row,) = [
        r
        for r in eh_templates.template_meta(template_id)["ledger"]
        if r["item"] == "genset efficiency"
    ]
    assert (
        row["source"] == "assumed"
        and row["value"].startswith("35%")
        and "already stand" in row["note"]
    )


def test_a_site_says_it_for_its_own_fuel_and_only_with_gensets():
    def rows(params):
        return [
            r["value"]
            for r in eh_site.template_meta(eh_site.site_params(params))["ledger"]
            if r["item"] == "genset efficiency"
        ]

    assert rows({"site_type": "industrial"}) == ["48% of the fuel's energy"]
    none = {
        "site_type": "industrial",
        "existing": {"gensets": {"count": 0}},
        "candidates": {"genset": {"enabled": False}},
    }
    assert rows(none) == []


def _net(**gen):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Carrier", "grid", co2_emissions=0.35)
    n.add("Carrier", "hydrogen", co2_emissions=0.0)
    n.add("Generator", "unit", bus="b", **({"carrier": "gas", "p_nom": 1.0} | gen))
    return n


@pytest.mark.parametrize(
    ("gen", "named"),
    [
        ({}, True),  # PyPSA's default
        ({"efficiency": 1.0}, True),
        ({"efficiency": 0.0}, True),
        ({"efficiency": float("nan")}, True),
        ({"efficiency": 0.4}, False),
        (
            {
                "efficiency": pd.Series(
                    [0.4, 0.5], pd.date_range("2030-01-01", periods=2, freq="h")
                )
            },
            False,
        ),
        ({"carrier": "grid"}, False),  # counted per MWh of electricity
        ({"carrier": "hydrogen"}, False),  # no CO2
        (
            {"fuel_curve_slope": 2.2, "fuel_curve_no_load": 0.1, "fuel_price": 60.0},
            False,
        ),
    ],
)
def test_which_units_are_named(gen, named):
    curve = {k: gen[k] for k in gen if k.startswith("fuel_")}
    n = _net(**{k: v for k, v in gen.items() if k not in curve})
    for column, value in curve.items():
        n.generators[column] = value
    assert fuel_units_without_efficiency(n) == (["unit"] if named else [])


def test_a_stated_co2_figure_is_an_answer():
    n = _net()
    n.generators_t["eh_co2_t_per_mwh"] = pd.DataFrame({"unit": 0.45}, index=n.snapshots)
    assert fuel_units_without_efficiency(n) == []


def test_every_co2_total_names_the_unit_and_the_check_before_a_run_too():
    n = _run_at_full_load(_net())
    said = efficiency_note(["unit"])
    assert said.startswith("“unit” has no efficiency") and "too low" in said
    assert _emissions(n)["efficiency_note"] == said
    assert _compute_emissions_summary(n, [], False, True).efficiency_note == said
    (issue,) = _check_fuel_efficiency(n)
    assert (issue.code, issue.name, issue.message) == (
        "generator_fuel_no_efficiency",
        "unit",
        said,
    )
    n.generators.efficiency = 0.4
    assert _emissions(n)["efficiency_note"] is None
    assert _compute_emissions_summary(n, [], False, True).efficiency_note is None
    assert _check_fuel_efficiency(n) == []


def test_a_long_list_is_cut_and_counted():
    said = efficiency_note([f"g{i}" for i in range(7)])
    assert "“g0”, “g1”, “g2”, “g3”, “g4” and 2 more." in said and "g5" not in said


HOURS = pd.date_range("2030-01-01", periods=2, freq="h")


@pytest.mark.parametrize(
    "carrier",
    ["natural_gas", "gas_turbine", "Hard-Coal", "LNG", "HFO", "kerosene", "propane"],
)
def test_other_spellings_of_a_fuel_are_named_too(carrier):
    n = _net()
    n.add("Carrier", carrier, co2_emissions=0.2)
    n.generators["carrier"] = carrier
    assert fuel_units_without_efficiency(n) == ["unit"]


@pytest.mark.parametrize(
    ("per_hour", "own", "named"),
    [
        ([float("nan"), 0.4], 1.0, True),  # an hour falls back on 100 %
        ([1.0, 1.0], 0.4, True),
        ([float("nan"), 0.4], 0.35, False),
    ],
)
def test_an_efficiency_per_hour_answers_only_when_every_hour_has_one(
    per_hour, own, named
):
    n = _net(efficiency=own)
    n.generators_t["efficiency"] = pd.DataFrame({"unit": per_hour}, index=n.snapshots)
    assert fuel_units_without_efficiency(n) == (["unit"] if named else [])


@pytest.mark.parametrize(("bus_carrier", "co2"), [("gas", 0.0), ("site fuel", 0.2)])
def test_a_fuel_supply_is_right_at_one_and_not_named(bus_carrier, co2):
    """Known by the bus's name or by its CO2: either is enough."""
    n = _net()
    if bus_carrier not in n.carriers.index:
        n.add("Carrier", bus_carrier)
    n.carriers.loc[bus_carrier, "co2_emissions"] = co2
    n.add("Carrier", "natural gas", co2_emissions=0.2)
    n.add("Bus", "fuel bus", carrier=bus_carrier)
    n.generators["carrier"], n.generators["bus"] = "natural gas", "fuel bus"
    assert fuel_units_without_efficiency(n) == []


def test_a_fuel_without_co2_is_not_named():
    n = _net()
    n.carriers["co2_emissions"] = 0.0
    assert fuel_units_without_efficiency(n) == []


def test_five_names_are_said_whole():
    assert "“g0”, “g1”, “g2”, “g3”, “g4”. Their" in efficiency_note(
        [f"g{i}" for i in range(5)]
    )


def test_a_unit_that_did_not_run_leaves_the_total_right():
    n = _run_at_full_load(_net())
    n.generators_t.p.loc[:, "unit"] = 0.0
    assert _emissions(n)["efficiency_note"] is None
    assert _compute_emissions_summary(n, [], False, True).efficiency_note is None
    assert len(_check_fuel_efficiency(n)) == 1  # still said before a run


def test_the_report_prints_the_sentence_beside_both_totals_and_no_empty_row():
    from services.reports import network_chapters as chapters

    def payloads(note):
        read = {
            "emissions": {"total_tCO2": 3.5, "by_carrier": [], "efficiency_note": note}
        }
        return chapters._headline(None, read), chapters._emissions(read)

    for payload in payloads("too low, because"):
        assert payload[chapters.CO2_NOTE] == "too low, because"
    for payload in payloads(None):
        assert chapters.CO2_NOTE not in payload


def test_the_trade_off_curve_says_it_too():
    from services.adequacy.front_words import _notices

    assert (
        _notices({"efficiency_note": "said"}) == ["said"]
        and _notices({"efficiency_note": None}) == []
    )


def test_the_microgrids_plan_is_the_one_from_before():
    """An efficiency changes the CO2 alone: with it set back to 1, cost, sizes and dispatch are the same."""
    solved = []
    for efficiency in (None, 1.0):
        n = eh_templates.BUILDERS["eh_microgrid"]()
        if efficiency is not None:
            n.generators.loc[_fuel_units(n).index, "efficiency"] = efficiency
        assert (
            n.optimize(solver_name="highs", solver_options={"output_flag": False})[1]
            == "optimal"
        )
        solved.append(n)
    new, old = solved
    assert new.objective == pytest.approx(old.objective, rel=1e-12)
    pd.testing.assert_frame_equal(new.generators_t.p, old.generators_t.p)
    pd.testing.assert_series_equal(
        new.storage_units.p_nom_opt, old.storage_units.p_nom_opt
    )
    assert _emissions(new)["total_tCO2"] == pytest.approx(
        _emissions(old)["total_tCO2"] / 0.35
    )


def test_a_fuel_price_sensitivity_now_reaches_the_gensets():
    from services.study_chain.bundle import apply_fuel_price

    n = eh_templates.BUILDERS["eh_microgrid"]()
    apply_fuel_price(n, 1.5)
    assert set(_fuel_units(n).marginal_cost) == {390.0}


@pytest.mark.parametrize("kind", ["n1_generation", "n1_conversion"])
def test_the_spare_unit_of_a_redundancy_option_states_it(kind):
    from services.adequacy.redundancy import apply_redundancy_scenario

    n = pypsa.Network()
    n.set_snapshots(HOURS)
    n.add("Carrier", "gas", co2_emissions=0.2)
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "load", bus="b", p_set=1.0)
    apply_redundancy_scenario(n, kind)
    gas = n.generators[n.generators.carrier == "gas"]
    assert len(gas) and gas.efficiency.tolist() == pytest.approx([0.41] * len(gas))
