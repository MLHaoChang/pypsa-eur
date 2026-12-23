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
from services.co2_override import efficiency_note, fuel_units_without_efficiency
from services.compare.emissions import _compute_emissions_summary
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
        assert efficiency == {"diesel-genset": 0.35, "gas-genset": 0.41}[technology]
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

    assert rows({"site_type": "industrial"}) == ["41% of the fuel's energy"]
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
    assert "for unit." in said and "too low" in said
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
    assert "g0, g1, g2, g3, g4 and 2 more." in said and "g5" not in said
